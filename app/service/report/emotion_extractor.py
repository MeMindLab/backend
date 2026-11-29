from uuid import UUID
from fastapi import Depends
from pydantic import BaseModel, Field

from langchain_core.output_parsers import JsonOutputParser

from app.repository.chat import MessageRepository
from app.service.llm import OpenAIClient, PromptGenerator
from .message_getter import MessageGetter


class Emotions(BaseModel):
    happy: int = Field(..., ge=0, le=6)
    joyful: int = Field(..., ge=0, le=6)
    comfortable: int = Field(..., ge=0, le=6)
    annoyed: int = Field(..., ge=0, le=6)
    lethargic: int = Field(..., ge=0, le=6)
    sadness: int = Field(..., ge=0, le=6)


class EmotionAnalysis(BaseModel):
    sentiment: int
    emotions: Emotions
    reasoning: str


class EmotionExtractor:
    def __init__(
        self,
        message_getter: MessageGetter = Depends(MessageGetter),
        openai_chat_client: OpenAIClient = Depends(OpenAIClient),
        message_repository: MessageRepository = Depends(),
    ):
        self.llm = openai_chat_client.chat_instance
        self.prompt = PromptGenerator().generate_emotion_prompt()
        self.message_repository = message_repository
        self.message_getter = message_getter

    async def get_emotions(self, conversation_id: UUID):
        chat_history = await self.message_getter.get_chat_history(conversation_id)
        output_parser = JsonOutputParser(pydantic_object=EmotionAnalysis)
        chain = self.prompt | self.llm | output_parser

        response = await chain.ainvoke({"conversation": chat_history})

        # LLM이 "Sadness"처럼 대소문자를 섞어 답해도 저장 시 키 조회가 되도록 소문자로 통일
        response["emotions"] = {
            key.lower(): value for key, value in response["emotions"].items()
        }

        return response
