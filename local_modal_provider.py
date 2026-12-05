"""Local, non-streaming OpenAI-compatible chat endpoint. Run one Uvicorn worker."""
import os
import secrets
import threading
import time
import uuid
from contextlib import asynccontextmanager
from typing import Literal, Optional
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Header
from pydantic import BaseModel, Field

load_dotenv(Path(__file__).resolve().parent / '.env')
MODEL_ID = os.getenv('LOCAL_MODEL_ID', 'Qwen/Qwen2.5-0.5B-Instruct')
MODEL_PATH = os.getenv('LOCAL_MODEL_PATH', MODEL_ID)
API_KEY = os.getenv('LOCAL_SERVER_API_KEY', '')
MAX_CONTEXT = int(os.getenv('LOCAL_CONTEXT_TOKENS', '8192'))
MAX_OUTPUT = int(os.getenv('LOCAL_MAX_OUTPUT_TOKENS', '2500'))
lock = threading.Lock()

@asynccontextmanager
async def lifespan(app):
    import torch
    from transformers import AutoTokenizer, AutoModelForCausalLM
    device = os.getenv('LOCAL_DEVICE', 'auto')
    if device == 'auto':
        device = 'cuda' if torch.cuda.is_available() else 'cpu'
    app.state.tokenizer = AutoTokenizer.from_pretrained(MODEL_PATH, local_files_only=True, trust_remote_code=False)
    app.state.model = AutoModelForCausalLM.from_pretrained(MODEL_PATH, local_files_only=True, trust_remote_code=False,
        torch_dtype=torch.float16 if device == 'cuda' else torch.float32).to(device).eval()
    app.state.device = device
    yield

app = FastAPI(title='EduSync local LLM', lifespan=lifespan)

class Message(BaseModel):
    role: Literal['system', 'user', 'assistant']
    content: str = Field(max_length=100000)

class ChatRequest(BaseModel):
    model: str
    messages: list[Message] = Field(min_length=1, max_length=64)
    temperature: float = Field(default=0.2, ge=0, le=2)
    max_tokens: Optional[int] = Field(default=None, ge=1)
    max_completion_tokens: Optional[int] = Field(default=None, ge=1)
    stream: bool = False
    response_format: Optional[dict] = None

def authorize(authorization):
    if API_KEY and not secrets.compare_digest(authorization or '', 'Bearer ' + API_KEY):
        raise HTTPException(401, 'Invalid API key')

@app.get('/health')
def health():
    return {'status': 'ready', 'model': MODEL_ID}

@app.get('/v1/models')
def models(authorization: Optional[str] = Header(default=None)):
    authorize(authorization)
    return {'object': 'list', 'data': [{'id': MODEL_ID, 'object': 'model', 'created': 0, 'owned_by': 'local'}]}

@app.post('/v1/chat/completions')
def complete(req: ChatRequest, authorization: Optional[str] = Header(default=None)):
    authorize(authorization)
    if req.model != MODEL_ID:
        raise HTTPException(404, 'Model not served')
    if req.stream or (req.response_format and req.response_format.get('type') != 'text'):
        raise HTTPException(400, 'Streaming and constrained JSON are not supported; set LLM_JSON_MODE=false')
    limit = req.max_completion_tokens or req.max_tokens or 512
    if limit > MAX_OUTPUT:
        raise HTTPException(400, 'Output token limit exceeded')
    if not lock.acquire(blocking=False):
        raise HTTPException(429, 'Model busy; retry later')
    try:
        import torch
        tok, model = app.state.tokenizer, app.state.model
        text = tok.apply_chat_template([m.model_dump() for m in req.messages], tokenize=False, add_generation_prompt=True)
        inputs = tok(text, return_tensors='pt', add_special_tokens=False).to(app.state.device)
        n = inputs.input_ids.shape[-1]
        if n + limit > min(MAX_CONTEXT, getattr(model.config, 'max_position_embeddings', MAX_CONTEXT)):
            raise HTTPException(400, 'Context limit exceeded; reduce input or output tokens')
        kwargs = {'max_new_tokens': limit, 'do_sample': req.temperature > 0, 'pad_token_id': tok.pad_token_id or tok.eos_token_id}
        if req.temperature > 0:
            kwargs['temperature'] = req.temperature
        with torch.inference_mode():
            output = model.generate(**inputs, **kwargs)
        generated = output[0, n:]
        count = len(generated)
        return {'id': 'chatcmpl-' + uuid.uuid4().hex, 'object': 'chat.completion', 'created': int(time.time()), 'model': MODEL_ID,
                'choices': [{'index': 0, 'message': {'role': 'assistant', 'content': tok.decode(generated, skip_special_tokens=True)}, 'finish_reason': 'length' if count >= limit else 'stop'}],
                'usage': {'prompt_tokens': n, 'completion_tokens': count, 'total_tokens': n + count}}
    finally:
        lock.release()

if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=int(os.getenv('LOCAL_PORT', '8000')), workers=1)
