import asyncio
import json
import logging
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

logger = logging.getLogger(__name__)
settings = get_settings()


class DeleterWorker:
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
        self.search_service = SearchService()
        await self.search_service.initialize()

        self.cache_service = CacheService()
        await self.cache_service.initialize()

        self.document_service = DocumentService(
            search_service=self.search_service,
            cache_service=self.cache_service,
            rate_limiter=None
        )

        await init_db()

        self.connection = await aio_pika.connect_robust(settings.rabbitmq_url)
        self.channel = await self.connection.channel()
        await self.channel.set_qos(prefetch_count=10)

        self.queue = await self.channel.declare_queue(
            "deletion",
            durable=True
        )

        logger.info("Deleter worker initialized")

    async def process_message(self, message: AbstractIncomingMessage):
        """Process deletion message."""
        async with message.process():
            try:
                data = json.loads(message.body.decode())
                tenant_id = data["tenant_id"]
                doc_id = data["doc_id"]

                logger.info(f"Deleting document {doc_id} for tenant {tenant_id}")

                async for db in get_db():
                    success = await self.document_service.delete_document_async(db, tenant_id, doc_id)
                    if success:
                        logger.info(f"Successfully deleted {doc_id}")
                    else:
                        logger.error(f"Failed to delete {doc_id}")

            except Exception as e:
                logger.error(f"Error processing deletion message: {e}")

    async def start(self):
        """Start consuming messages."""
        self.running = True
        logger.info("Starting deleter worker...")

        async with self.queue.iterator() as queue_iter:
            async for message in queue_iter:
                if not self.running:
                    break
                await self.process_message(message)

    async def stop(self):
        """Stop worker gracefully."""
        logger.info("Stopping deleter worker...")
        self.running = False

        if self.connection:
            await self.connection.close()

        await close_db()
        await self.search_service.close()
        await self.cache_service.close()

        logger.info("Deleter worker stopped")


async def main():
    """Main entry point."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )

    worker = DeleterWorker()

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