"""Engine AI nhúng trực tiếp trong backend Python bằng PyTorch + Hugging Face Transformers.

- Không cần Ollama, không cần dịch vụ AI bên ngoài, không dùng DLL bên thứ ba bị Windows chặn.
- LLM: AutoModelForCausalLM + AutoTokenizer (tự động chọn CUDA nếu có, ngược lại chạy CPU).
- Embedding: AutoModel + AutoTokenizer với mean pooling + L2 normalize bằng thuần PyTorch.
- Hỗ trợ chế độ OFFLINE_MODE=true sau khi đã tải model vào thư mục ./models.
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Iterator

import torch
import torch.nn.functional as F
from transformers import AutoModel, AutoModelForCausalLM, AutoTokenizer, TextIteratorStreamer

from app.config import settings


@dataclass
class ChatResult:
    content: str
    prompt_tokens: int
    completion_tokens: int
    elapsed_seconds: float
    tokens_per_second: float
    device: str


class EmbeddedAIEngine:
    """Quản lý vòng đời và inference cho LLM và Embedding trực tiếp trong backend Python."""

    def __init__(self) -> None:
        self._llm_model: Any = None
        self._llm_tokenizer: Any = None
        self._llm_device: str = "cpu"

        self._embed_model: Any = None
        self._embed_tokenizer: Any = None
        self._embed_device: str = "cpu"
        self._embed_dim: int | None = None

        self._llm_lock = threading.Lock()
        self._embed_lock = threading.Lock()

        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        if settings.OFFLINE_MODE:
            os.environ["HF_HUB_OFFLINE"] = "1"
            os.environ["TRANSFORMERS_OFFLINE"] = "1"

        settings.MODELS_DIR.mkdir(parents=True, exist_ok=True)
        (settings.MODELS_DIR / "llm").mkdir(parents=True, exist_ok=True)
        (settings.MODELS_DIR / "embed").mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _resolve_device(preference: str) -> str:
        pref = preference.strip().lower()
        if pref == "auto":
            return "cuda" if torch.cuda.is_available() else "cpu"
        if pref == "cuda" and not torch.cuda.is_available():
            return "cpu"
        return pref

    # ------------------------------------------------------------------
    # LLM (PyTorch + Hugging Face Transformers)
    # ------------------------------------------------------------------
    def load_llm(self) -> tuple[Any, Any, str]:
        if self._llm_model is not None and self._llm_tokenizer is not None:
            return self._llm_model, self._llm_tokenizer, self._llm_device

        with self._llm_lock:
            if self._llm_model is not None and self._llm_tokenizer is not None:
                return self._llm_model, self._llm_tokenizer, self._llm_device

            device = self._resolve_device(settings.LLM_DEVICE)
            cache_dir = str(settings.MODELS_DIR / "llm")
            dtype = torch.float16 if device == "cuda" else torch.float32

            tokenizer = AutoTokenizer.from_pretrained(
                settings.LLM_MODEL_ID,
                cache_dir=cache_dir,
                local_files_only=settings.OFFLINE_MODE,
            )
            model = AutoModelForCausalLM.from_pretrained(
                settings.LLM_MODEL_ID,
                cache_dir=cache_dir,
                local_files_only=settings.OFFLINE_MODE,
                dtype=dtype,
                low_cpu_mem_usage=True,
                use_kernels=False,
            )
            model.to(device)
            model.eval()

            self._llm_tokenizer = tokenizer
            self._llm_model = model
            self._llm_device = device
            return self._llm_model, self._llm_tokenizer, self._llm_device

    def chat(
        self,
        messages: list[dict[str, str]],
        max_new_tokens: int | None = None,
        temperature: float | None = None,
    ) -> ChatResult:
        """Sinh câu trả lời bằng Hugging Face Transformers + PyTorch (thread-safe)."""
        model, tokenizer, device = self.load_llm()
        temp = settings.LLM_TEMPERATURE if temperature is None else temperature
        max_tokens = max_new_tokens or settings.LLM_MAX_NEW_TOKENS

        prompt_text = tokenizer.apply_chat_template(
            messages,
            tokenize=False,
            add_generation_prompt=True,
        )
        inputs = tokenizer(prompt_text, return_tensors="pt").to(device)
        prompt_tokens = int(inputs["input_ids"].shape[1])

        gen_kwargs: dict[str, Any] = {
            "max_new_tokens": max_tokens,
            "pad_token_id": tokenizer.eos_token_id,
        }
        if temp and temp > 0:
            gen_kwargs["do_sample"] = True
            gen_kwargs["temperature"] = temp
            gen_kwargs["top_p"] = 0.9
        else:
            gen_kwargs["do_sample"] = False

        t0 = time.perf_counter()
        with self._llm_lock, torch.inference_mode():
            output_ids = model.generate(**inputs, **gen_kwargs)
        elapsed = time.perf_counter() - t0

        new_token_ids = output_ids[0][prompt_tokens:]
        completion_tokens = int(new_token_ids.shape[0])
        content = tokenizer.decode(new_token_ids, skip_special_tokens=True).strip()
        tps = completion_tokens / elapsed if elapsed > 0 and completion_tokens > 0 else 0.0

        return ChatResult(
            content=content,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            elapsed_seconds=elapsed,
            tokens_per_second=tps,
            device=device,
        )

    def stream_chat(
        self,
        messages: list[dict[str, str]],
        max_new_tokens: int | None = None,
        temperature: float | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Sinh câu trả lời dạng luồng (token-by-token) giống ChatGPT bằng TextIteratorStreamer."""
        model, tokenizer, device = self.load_llm()
        temp = settings.LLM_TEMPERATURE if temperature is None else temperature
        max_tokens = max_new_tokens or settings.LLM_MAX_NEW_TOKENS

        prompt_text = tokenizer.apply_chat_template(
            messages,
            tokenize=False,
            add_generation_prompt=True,
        )
        inputs = tokenizer(prompt_text, return_tensors="pt").to(device)
        prompt_tokens = int(inputs["input_ids"].shape[1])

        streamer = TextIteratorStreamer(
            tokenizer,
            skip_prompt=True,
            skip_special_tokens=True,
        )

        gen_kwargs: dict[str, Any] = {
            **inputs,
            "max_new_tokens": max_tokens,
            "pad_token_id": tokenizer.eos_token_id,
            "streamer": streamer,
        }
        if temp and temp > 0:
            gen_kwargs["do_sample"] = True
            gen_kwargs["temperature"] = temp
            gen_kwargs["top_p"] = 0.9
        else:
            gen_kwargs["do_sample"] = False

        error_holder: list[BaseException] = []
        t0 = time.perf_counter()

        def _run_generate() -> None:
            try:
                with self._llm_lock, torch.inference_mode():
                    model.generate(**gen_kwargs)
            except BaseException as exc:
                error_holder.append(exc)
                streamer.end()

        worker = threading.Thread(target=_run_generate, daemon=True)
        worker.start()

        chunks: list[str] = []
        for piece in streamer:
            if piece:
                chunks.append(piece)
                yield {"type": "delta", "content": piece}

        worker.join()
        if error_holder:
            raise error_holder[0]

        elapsed = time.perf_counter() - t0
        full_text = "".join(chunks).strip()
        completion_tokens = len(tokenizer.encode(full_text, add_special_tokens=False)) if full_text else 0
        tps = completion_tokens / elapsed if elapsed > 0 and completion_tokens > 0 else 0.0

        yield {
            "type": "done",
            "content": full_text,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "elapsed_seconds": elapsed,
            "tokens_per_second": tps,
            "device": device,
        }

    # ------------------------------------------------------------------
    # Embedding (PyTorch + Hugging Face Transformers — không cần scipy/sklearn)
    # ------------------------------------------------------------------
    def load_embedder(self) -> tuple[Any, Any, str]:
        if self._embed_model is not None and self._embed_tokenizer is not None:
            return self._embed_model, self._embed_tokenizer, self._embed_device

        with self._embed_lock:
            if self._embed_model is not None and self._embed_tokenizer is not None:
                return self._embed_model, self._embed_tokenizer, self._embed_device

            device = self._resolve_device(settings.EMBED_DEVICE)
            cache_dir = str(settings.MODELS_DIR / "embed")

            tokenizer = AutoTokenizer.from_pretrained(
                settings.EMBED_MODEL_ID,
                cache_dir=cache_dir,
                local_files_only=settings.OFFLINE_MODE,
            )
            model = AutoModel.from_pretrained(
                settings.EMBED_MODEL_ID,
                cache_dir=cache_dir,
                local_files_only=settings.OFFLINE_MODE,
                use_kernels=False,
            )
            model.to(device)
            model.eval()

            self._embed_tokenizer = tokenizer
            self._embed_model = model
            self._embed_device = device
            self._embed_dim = int(model.config.hidden_size)
            return self._embed_model, self._embed_tokenizer, self._embed_device

    @property
    def embedding_dimension(self) -> int:
        if self._embed_dim is None:
            self.load_embedder()
        assert self._embed_dim is not None
        return self._embed_dim

    def _format_for_e5(self, texts: list[str], is_query: bool) -> list[str]:
        """Các model họ E5 đạt chất lượng tìm kiếm tốt nhất khi thêm tiền tố query:/passage:."""
        if "e5" in settings.EMBED_MODEL_ID.lower():
            prefix = "query: " if is_query else "passage: "
            return [t if t.startswith(prefix) else f"{prefix}{t}" for t in texts]
        return texts

    @staticmethod
    def _average_pool(last_hidden_states: torch.Tensor, attention_mask: torch.Tensor) -> torch.Tensor:
        mask_expanded = attention_mask.unsqueeze(-1).expand(last_hidden_states.size()).float()
        sum_embeddings = torch.sum(last_hidden_states * mask_expanded, dim=1)
        sum_mask = mask_expanded.sum(dim=1).clamp(min=1e-9)
        return sum_embeddings / sum_mask

    def _encode(self, texts: list[str], batch_size: int = 16) -> list[list[float]]:
        model, tokenizer, device = self.load_embedder()
        all_vectors: list[list[float]] = []

        with self._embed_lock, torch.inference_mode():
            for i in range(0, len(texts), batch_size):
                batch = texts[i : i + batch_size]
                encoded = tokenizer(
                    batch,
                    padding=True,
                    truncation=True,
                    max_length=512,
                    return_tensors="pt",
                ).to(device)
                outputs = model(**encoded)
                pooled = self._average_pool(outputs.last_hidden_state, encoded["attention_mask"])
                normalized = F.normalize(pooled, p=2, dim=1)
                all_vectors.extend(normalized.cpu().tolist())

        return all_vectors

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        formatted = self._format_for_e5(texts, is_query=False)
        return self._encode(formatted)

    def embed_query(self, text: str) -> list[float]:
        formatted = self._format_for_e5([text], is_query=True)
        return self._encode(formatted)[0]


# Singleton dùng chung trong toàn backend FastAPI
ai_engine = EmbeddedAIEngine()
