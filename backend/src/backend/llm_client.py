import httpx
from fastapi import HTTPException

class LLMClient:
    def __init__(self,base_url="http://127.0.0.1:8080"):
        self.base_url=base_url
        self.timeout=256

    async def chat_completions(self, messages:list, max_tokens:int=256, temperature:float=0.7):
        url=f"{self.base_url}/v1/chat/completions"
        payload={
                 "messages":messages,
                 "max_tokens":max_tokens,
                 "temperature":temperature,
                 "stream":False
                 }
        
        async with httpx.AsyncClient(timeout=self.timeout) as Client:
            try:
                response= await Client.post(url,json=payload)
                response.raise_for_status()
                data=response.json()
                return data["choices"][0]["message"]["content"]
            except:
                raise HTTPException(status_code=503, detail="LLM Server Unavailable !")
                

