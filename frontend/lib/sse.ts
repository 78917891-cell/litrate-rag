/** 极简 SSE 客户端：EventSource 不支持 POST，手写解析后端 /chat/stream 的 event + data。 */

export type SSEEvent = { event: string; data: Record<string, unknown> };

export async function postSSE<T = SSEEvent>(
  url: string,
  body: unknown,
  onEvent: (event: T) => void,
  signal?: AbortSignal,
): Promise<void> {
  let res: Response;
  try {
    res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
  } catch (err) {
    if ((err as Error)?.name !== "AbortError") {
      onEvent({ event: "error", data: { message: "无法连接后端服务" } } as unknown as T);
    }
    return;
  }

  if (!res.ok || !res.body) {
    onEvent({ event: "error", data: { message: `后端返回 ${res.status}` } } as unknown as T);
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const chunks = buffer.split("\n\n");
      buffer = chunks.pop() ?? "";
      for (const chunk of chunks) {
        const parsed = parseChunk(chunk);
        if (parsed) onEvent(parsed as T);
      }
    }
  } catch (err) {
    if ((err as Error)?.name !== "AbortError") {
      onEvent({ event: "error", data: { message: "流式读取中断" } } as unknown as T);
    }
  }
}

function parseChunk(chunk: string): SSEEvent | null {
  const lines = chunk.split("\n").filter((l) => l.length > 0);
  let event = "message";
  let data = "";
  for (const line of lines) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) data += line.slice(5).trim();
  }
  if (!data) return null;
  try {
    return { event, data: JSON.parse(data) };
  } catch {
    return { event, data: { raw: data } };
  }
}
