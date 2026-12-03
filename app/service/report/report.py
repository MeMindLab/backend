from uuid import UUID
from datetime import date
from fastapi import Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_db
from app.repository.chat import ConversationRepository
from app.repository.lemon import LemonRepository
from app.repository.report import ReportRepository
from app.service.report import KeywordExtractor, EmotionExtractor, SummaryExtractor
from app.schemas.report import (
    ReportSummaryBase,
    EmotionBase,
    ReportBase,
    ReportCreateResponse,
    WeeklyScore,
)
from app.utils.image import ImageUtil
from .message_getter import MessageGetter
from .. import LemonService


class ReportService:
    def __init__(
        self,
        keyword_extractor: KeywordExtractor = Depends(KeywordExtractor),
        summary_extractor: SummaryExtractor = Depends(SummaryExtractor),
        emotion_extractor: EmotionExtractor = Depends(EmotionExtractor),
        report_repository: ReportRepository = Depends(ReportRepository),
        message_getter: MessageGetter = Depends(MessageGetter),
        image_util: ImageUtil = Depends(ImageUtil),
        lemon_service: LemonService = Depends(LemonService),
        conversation_repository: ConversationRepository = Depends(
            ConversationRepository
        ),
        lemon_repository: LemonRepository = Depends(LemonRepository),
        session: AsyncSession = Depends(get_db),
    ):
        # 같은 요청 안에서는 모든 리포지토리가 이 세션을 함께 쓴다.
        self.session = session
        self.lemon_repository = lemon_repository
        self.conversation_repository = conversation_repository
        self.keyword_extractor = keyword_extractor
        self.summary_extractor = summary_extractor
        self.emotion_extractor = emotion_extractor
        self.report_repository = report_repository
        self.message_getter = message_getter
        self.image_util = image_util
        self.lemon_service = lemon_service

    async def get_daily_report(
        self, conversation_id: UUID, user_id: UUID
    ) -> ReportBase:
        report = await self.report_repository.get_report_by_conversation_id(
            conversation_id, user_id
        )
        if report is None:
            raise HTTPException(status_code=404, detail="Report not found")

        chat_history = await self.message_getter.get_chat_history(conversation_id)

        report_summary = ReportSummaryBase(
            summary=report.report_summary.contents,
            tags=[tag for tag in report.report_summary.tags[0].tags]
            if report.report_summary.tags
            else [],
        )

        emotion = report.emotions
        percentages = emotion.calculate_percentages()

        emotions_base = EmotionBase(
            comfortable_percentage=percentages["comfortable_percentage"],
            happy_percentage=percentages["happy_percentage"],
            sad_percentage=percentages["sad_percentage"],
            joyful_percentage=percentages["joyful_percentage"],
            annoyed_percentage=percentages["annoyed_percentage"],
            lethargic_percentage=percentages["lethargic_percentage"],
            total_score=emotion.total_score,
        )

        images = await self.report_repository.get_images_by_conversation_id(
            conversation_id
        )

        image_urls = [
            await self.image_util.get_image_url_by_path(image.path) for image in images
        ]

        response = ReportBase(
            report_id=report.id,
            report_summary=report_summary,
            emotions=emotions_base,
            conversation_id=report.conversation_id,
            drawing_diary=report.drawing_diary,
            chat_history=chat_history,
            images=image_urls,
        )

        return response

    async def get_daily_report_by_id(self, report_id: UUID, user_id: UUID):
        report = await self.report_repository.get_report_by_id(report_id, user_id)
        if report is None:
            raise HTTPException(status_code=404, detail="Report not found")

        chat_history = await self.message_getter.get_chat_history(
            report.conversation_id
        )
        report_summary = ReportSummaryBase(
            summary=report.report_summary.contents,
            tags=[tag for tag in report.report_summary.tags[0].tags]
            if report.report_summary.tags
            else [],
        )

        emotion = report.emotions
        percentages = emotion.calculate_percentages()

        emotions_base = EmotionBase(
            comfortable_percentage=percentages["comfortable_percentage"],
            happy_percentage=percentages["happy_percentage"],
            sad_percentage=percentages["sad_percentage"],
            joyful_percentage=percentages["joyful_percentage"],
            annoyed_percentage=percentages["annoyed_percentage"],
            lethargic_percentage=percentages["lethargic_percentage"],
            total_score=emotion.total_score,
        )

        images = await self.report_repository.get_images_by_conversation_id(
            report.conversation_id
        )

        image_urls = [
            await self.image_util.get_image_url_by_path(image.path) for image in images
        ]

        response = ReportBase(
            report_id=report.id,
            report_summary=report_summary,
            emotions=emotions_base,
            conversation_id=report.conversation_id,
            drawing_diary=report.drawing_diary,
            chat_history=chat_history,
            images=image_urls,
        )

        return response

    async def create_report(
        self, conversation_id: UUID, user_id: UUID
    ) -> ReportCreateResponse:
        # 남의 대화로는 LLM 호출도 레몬 확인도 하지 않도록 가장 먼저 확인한다.
        conversation = await self.conversation_repository.get_owned_conversation(
            conversation_id, user_id
        )
        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversation not found")

        existing_report = await self.report_repository.get_report_by_conversation_id(
            conversation_id, user_id
        )

        if existing_report:
            raise HTTPException(
                status_code=400, detail="Report already exists for this conversation"
            )

        # 빠른 거절: 레몬이 없으면 LLM을 호출하지 않는다.
        lemon = await self.lemon_service.get_lemon_by_user_id(user_id)
        if lemon.lemon_count <= 0:
            raise HTTPException(status_code=400, detail="Insufficient lemons")

        chat_history = await self.message_getter.get_chat_history(conversation_id)
        # 읽기 트랜잭션을 끝내 LLM 응답을 기다리는 동안 DB 연결을 쥐지 않는다.
        await self.session.commit()

        keywords_result = await self.keyword_extractor.get_keywords(chat_history)
        keywords = keywords_result["keywords"]

        summary_result = await self.summary_extractor.get_summary(chat_history)
        summary = summary_result["summary"]

        emotion_result = await self.emotion_extractor.get_emotions(chat_history)

        # 레몬 차감과 리포트 저장은 함께 성공하거나 함께 취소된다.
        try:
            # 위의 잔액 확인 뒤에 다른 요청이 먼저 차감했을 수 있어 여기서 확정한다.
            if not await self.lemon_repository.try_decrement(user_id):
                raise HTTPException(status_code=400, detail="Insufficient lemons")

            report_summary = await self.report_repository.create_report_summary(summary)
            await self.report_repository.create_tags(keywords, report_summary.id)
            emotion = await self.report_repository.create_emotion(
                emotions=emotion_result["emotions"],
                sentiment=emotion_result["sentiment"],
            )
            report = await self.report_repository.create_report(
                drawing_diary_id=None,
                emotion_id=emotion.id,
                report_summary_id=report_summary.id,
                conversation_id=conversation_id,
            )
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            # 위의 기존 리포트 확인을 동시에 통과한 요청은 유니크 제약에서 막힌다.
            # asyncpg의 원래 예외는 exc.orig.__cause__에 있다 (exc.orig에는 제약 이름이 없다).
            constraint = getattr(exc.orig.__cause__, "constraint_name", None)
            if constraint != "uq_report_conversation_id":
                raise
            raise HTTPException(
                status_code=409, detail="Report already exists for this conversation"
            ) from exc
        except Exception:
            await self.session.rollback()
            raise

        return ReportCreateResponse(
            report_id=report.id,
            keyword=keywords,
        )

    async def get_search_reports(
        self, keywords, limit: int, user_id: UUID, cursor: str | None = None
    ):
        result = await self.report_repository.get_search_reports(
            keywords, limit=limit, cursor=cursor, user_id=user_id
        )

        return result

    async def get_monthly_reports(
        self, year: int, month: int, limit: int, cursor: UUID | None, user_id: UUID
    ):
        # 해당 월의 대화 리스트 가져오기
        reports = await self.report_repository.get_monthly_reports(
            month=month, year=year, cursor=cursor, limit=limit, user_id=user_id
        )

        return reports

    async def get_weekly_scores(
        self, target_date: date, user_id: UUID
    ) -> list[WeeklyScore]:
        reports = await self.report_repository.get_weekly_scores(target_date, user_id)

        weekly_scores = [
            WeeklyScore(
                date=report.created_at.strftime("%m/%d"),
                score=report.emotions.total_score if report.emotions else 0,
            )
            for report in reports
        ]
        return weekly_scores
