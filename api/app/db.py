from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from .config import settings

# prepare_threshold=None keeps us compatible with Neon's transaction-mode pooler.
engine = create_async_engine(
    settings.sqlalchemy_url,
    pool_size=10,
    max_overflow=10,
    pool_pre_ping=True,
    connect_args={"prepare_threshold": None},
)
Session = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with Session() as session:
        yield session
