import logging
from uuid import UUID
from fastapi import Depends


from typing import Optional
from sqlalchemy import select, delete, update
from app.models.lemon import Lemon
from app.core.dependencies import get_db

logger = logging.getLogger(__name__)


class LemonRepository:
    def __init__(self, session=Depends(get_db)):
        self.session = session

    async def get_lemon_by_user_id(self, user_id: UUID) -> Optional[Lemon]:
        query = select(Lemon).filter(Lemon.user_id == user_id)
        result = await self.session.execute(query)
        return result.scalar()

    async def try_decrement(self, user_id: UUID) -> bool:
        """잔량이 있을 때만 1을 차감하고, 차감했는지를 돌려준다.

        확인과 차감이 한 문장이라 동시에 요청이 와도 DB가 한 건만 통과시킨다.
        commit은 호출하는 쪽이 한다 (리포트 저장과 한 트랜잭션으로 묶기 위해).
        """
        query = (
            update(Lemon)
            .where(Lemon.user_id == user_id, Lemon.lemon_count > 0)
            .values(lemon_count=Lemon.lemon_count - 1)
            .returning(Lemon.id)
        )
        result = await self.session.execute(query)
        return result.scalar_one_or_none() is not None

    # save lemon
    async def save_lemon(self, lemon: Lemon) -> Lemon:
        try:
            self.session.add(lemon)
            await self.session.commit()  # 데이터베이스에 저장
            await self.session.refresh(lemon)  # 데이터베이스로부터 객체 새로고침
            return lemon
        except Exception as e:
            # 다시 던진 예외는 요청 로그가 스택트레이스와 함께 남긴다. 여기서는 위치만 남긴다.
            logger.warning("lemon save failed: %s", type(e).__name__)
            raise e
        finally:
            await self.session.close()  # 세션 닫

    async def update_lemon(self, lemon: Lemon) -> Lemon:
        try:
            self.session.add(lemon)
            await self.session.commit()
            await self.session.refresh(lemon)
            return lemon
        except Exception as e:
            logger.warning("lemon update failed: %s", type(e).__name__)
            await self.session.rollback()  # 롤백
            raise e
        finally:
            await self.session.close()

    async def delete_lemon(self, lemon_id: UUID) -> None:
        await self.session.execute(delete(Lemon).where(Lemon.id == lemon_id))
        await self.session.commit()

    async def delete_lemon_by_user_id(self, user_id: UUID) -> None:
        try:
            # 먼저 사용자와 연관된 레몬을 찾습니다.
            lemon = await self.get_lemon_by_user_id(user_id)
            if lemon:
                # 레몬이 존재하는 경우, 삭제합니다.
                await self.delete_lemon(lemon.id)
        except Exception as e:
            logger.warning("lemon delete failed: %s", type(e).__name__)
            await self.session.rollback()
            raise e
        finally:
            await self.session.close()
