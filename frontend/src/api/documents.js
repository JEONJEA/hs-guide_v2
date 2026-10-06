async function readResponse(response) {
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(body.message || body.detail || "문서 요청을 처리하지 못했습니다.");
    error.traceId = body.traceId;
    error.code = body.code;
    throw error;
  }
  return body;
}

export async function listDocuments(signal) {
  return readResponse(await fetch("/api/documents", { signal }));
}

async function postForm(url, form) {
  const controller = new AbortController();
  // The backend lease is 30 minutes; a browser timeout does not cancel server ingestion.
  const timer = setTimeout(() => controller.abort(), 30 * 60_000);
  try {
    return await readResponse(await fetch(url, { method: "POST", body: form, signal: controller.signal }));
  } catch (error) {
    if (error.name === "AbortError") throw new Error("응답을 기다리는 시간이 끝났습니다. 목록에서 처리 상태를 확인한 후 재처리해 주세요.");
    if (error instanceof TypeError) throw new Error("서버 연결이 끊겼습니다. 서버에서는 처리가 계속될 수 있으니 목록을 새로고침해 확인해 주세요.");
    throw error;
  } finally { clearTimeout(timer); }
}

export async function uploadDocument({ file, metadata, retryId }) {
  const form = new FormData();
  form.append("file", file);
  if (retryId == null) form.append("metadata", new Blob([JSON.stringify(metadata)], { type: "application/json" }));
  return postForm(retryId == null ? "/api/documents" : `/api/documents/${retryId}/retry`, form);
}

/** Rebuilds the chunks of a READY document; its previous chunks stay searchable if this fails. */
export async function reindexDocument({ id, file, documentType }) {
  const form = new FormData();
  form.append("file", file);
  form.append("documentType", documentType);
  return postForm(`/api/documents/${id}/reindex`, form);
}
