from fastapi import Depends, HTTPException
from pydantic import BaseModel

from langchain_core.output_parsers import JsonOutputParser
from langchain.output_parsers import OutputFixingParser


from app.repository.chat import MessageRepository
from app.service.llm import OpenAIClient, PromptGenerator


class SummaryResponse(BaseModel):
    summary: str


class SummaryExtractor:
    def __init__(
        self,
        openai_chat_client: OpenAIClient = Depends(OpenAIClient),
        message_repository: MessageRepository = Depends(),
    ):
        self.llm = openai_chat_client.chat_instance
        self.prompt = PromptGenerator().generate_summary_prompt()
        self.message_repository = message_repository

    async def get_summary(self, chat_history: list[dict]):
        json_output_parser = JsonOutputParser(pydantic_object=SummaryResponse)
        # OutputFixingParser로 JsonOutputParser를 감쌉니다.
        output_parser = OutputFixingParser.from_llm(
            parser=json_output_parser,
            llm=self.llm
        )
        chain = self.prompt | self.llm | output_parser

        response = await chain.ainvoke({"conversation": chat_history})

        return response
