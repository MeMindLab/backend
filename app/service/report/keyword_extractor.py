from fastapi import Depends, HTTPException
from pydantic import BaseModel
from typing import List

from langchain_core.output_parsers import JsonOutputParser

from app.repository.chat import MessageRepository
from app.service.llm import OpenAIClient, PromptGenerator


class KeywordsResponse(BaseModel):
    keywords: List[str]


class KeywordExtractor:
    def __init__(
        self,
        openai_chat_client: OpenAIClient = Depends(OpenAIClient),
        message_repository: MessageRepository = Depends(),
    ):
        self.llm = openai_chat_client.chat_instance
        self.prompt = PromptGenerator().generate_keyword_prompt()
        self.message_repository = message_repository

    async def get_keywords(self, chat_history: list[dict]) -> KeywordsResponse:
        output_parser = JsonOutputParser(pydantic_object=KeywordsResponse)
        chain = self.prompt | self.llm | output_parser

        response = await chain.ainvoke({"conversation": chat_history})

        return response
