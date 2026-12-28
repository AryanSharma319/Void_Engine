import asyncio
from backend.llm_client import LLMClient


async def main():
    llm = LLMClient()

    messages = [
        {
            "role": "user",
            "content": "Tell me all that you know about black holes."
        }
    ]

    response = await llm.chat_completions(messages)

    print("\nGemma 4 Response:")
    print(response)


if __name__ == "__main__":
    asyncio.run(main())
