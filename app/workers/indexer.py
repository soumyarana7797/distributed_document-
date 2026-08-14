import asyncio
import json
import logging
import os
import signal
import sys
from typing import Optional

import aio_pika
from aio_pika.abc import AbstractIncomingMessage

from app.config import get_settings
from app.services.database import get_db, init_db, close_db
from app.services.search_service import SearchService
from app.services.cache_service import CacheService
from app.services.document_service import DocumentService
from app.models import DocumentCreate

logger = logging.getLogger(__name__)
settings = get_settings()


class IndexerWorker:
    def __init__(self):
        self.connection: Optional[aio_pika.Connection] = None
        self.channel: Optional[aio_pika.Channel] = None
        self.queue: Optional[aio_pika.Queue] = None
        self.search_service: Optional[SearchService] = None
        self.cache_service: Optional[CacheService] = None
        self.document_service: Optional[DocumentService] = None
        self.running = False

    async def initialize(self):
        """Initialize worker connections."""
        # Initialize services
        self.search_service = SearchService()
        await self.search_service.initialize()

        self.cache_service = CacheService()
        await self.cache_service.initialize()

        self.document_service = DocumentService(
            search_service=self.search_service,
            cache_service=self.cache_service,
            rate_limiter=None  # Not needed in worker
        )

        # Initialize database
        await init_db()

        # Connect to RabbitMQ
        self.connection = await aio_pika.connect_robust(settings.rabbitmq_url)
        self.channel = await self.connection.channel()
        await self.channel.set_qos(prefetch_count=10)

        # Declare queue
        self.queue = await self.channel.declare_queue(
            "indexing",
            durable=True
        )

        logger.info("Indexer worker initialized")

    async def process_message(self, message: AbstractIncomingMessage):
        """Process indexing message."""
        async with message.process():
            try:
                data = json.loads(message.body.decode())
                tenant_id = data["tenant_id"]
                doc_id = data["doc_id"]
                document_data = data["document"]
                content_hash = data["content_hash"]
                created_at = data["created_at"]
                updated_at = data["updated_at"]

                logger.info(f"Indexing document {doc_id} for tenant {tenant_id}")

                document = DocumentCreate(**document_data)

                async for db in get_db():
                    success = await self.document_service.index_document_async(
                        db, tenant_id, doc_id, document, content_hash, created_at, updated_at
                    )
                    if success:
                        logger.info(f"Successfully indexed {doc_id}")
                    else:
                        logger.error(f"Failed to index {doc_id}")
                        # Could implement retry logic here

            except Exception as e:
                logger.error(f"Error processing message: {e}")
                # Message will be requeued or sent to DLQ based on config

    async def start(self):
        """Start consuming messages."""
        self.running = True
        logger.info("Starting indexer worker...")

        async with self.queue.iterator() as queue_iter:
            async for message in queue_iter:
                if not self.running:
                    break
                await self.process_message(message)

    async def stop(self):
        """Stop worker gracefully."""
        logger.info("Stopping indexer worker...")
        self.running = False

        if self.connection:
            await self.connection.close()

        await close_db()
        await self.search_service.close()
        await self.cache_service.close()

        logger.info("Indexer worker stopped")


async def main():
    """Main entry point."""
    # Setup logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )

    worker = IndexerWorker()

    # Handle shutdown signals
    def signal_handler(signum, frame):
        asyncio.create_task(worker.stop())

    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)

    try:
        await worker.initialize()
        await worker.start()
    except Exception as e:
        logger.error(f"Worker error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())