import aiohttp
import asyncio
import json

async def invoke_chute():
	api_token = "cpk_20689e1ab8e64ba8aa5a57ccbf818817.8e483a1a98ce5ce9bc7997d137734541.KPG6nNDy0TPjcvh5aDgMgs7V2J5b2IQr"  # Replace with your actual API token

	headers = {
		"Authorization": "Bearer " + api_token,
		"Content-Type": "application/json"
	}
	
	body =     {
      "model": "deepseek-ai/DeepSeek-R1",
      "messages": [
        {
          "role": "user",
          "content": "Tell me a 250 word story."
        }
      ],
      "stream": True,
      "max_tokens": 1024,
      "temperature": 0.7
    }

	async with aiohttp.ClientSession() as session:
		async with session.post(
			"https://llm.chutes.ai/v1/chat/completions", 
			headers=headers,
			json=body
		) as response:
			async for line in response.content:
				line = line.decode("utf-8").strip()
				if line.startswith("data: "):
					data = line[6:]
					if data == "[DONE]":
						break
					try:
						chunk = data.strip()
						if chunk:
							print(chunk)
					except Exception as e:
						print(f"Error parsing chunk: {e}")

asyncio.run(invoke_chute())