// Answers usually take 5-10 seconds, but model latency varies: the evaluation saw up to 25 seconds and
// manual checks up to 53 seconds. The UI tells the student when an answer is slow (SLOW_ANSWER_MS).
export const REQUEST_TIMEOUT_MS = 60_000;
export const SLOW_ANSWER_MS = 15_000;

export class ChatRequestError extends Error {
  /**
   * @param {"timeout" | "network" | "bad_request" | "unavailable" | "server"} kind
   */
  constructor(kind, message, { status, code, traceId } = {}) {
    super(message);
    this.name = "ChatRequestError";
    this.kind = kind;
    this.status = status;
    this.code = code;
    this.traceId = traceId;
  }
}

/**
 * Sends a question to POST /api/chat.
 * When the previous answer was NEEDS_CLARIFICATION, pass its `clarification` value unchanged so the
 * server continues the original question (SPEC 6.3).
 */
export async function requestAnswer({ question, clarification }, { timeoutMs = REQUEST_TIMEOUT_MS } = {}) {
  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), timeoutMs);

  let response;
  try {
    response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(clarification ? { question, clarification } : { question }),
      signal: controller.signal,
    });
  } catch (error) {
    if (error.name === "AbortError") {
      throw new ChatRequestError("timeout", "답변이 너무 오래 걸리고 있어요. 잠시 후 다시 시도해 주세요.");
    }
    throw new ChatRequestError("network", "서버에 연결할 수 없어요. 네트워크 상태를 확인한 뒤 다시 시도해 주세요.");
  } finally {
    window.clearTimeout(timeoutId);
  }

  if (response.ok) {
    return response.json();
  }

  const problem = await readProblem(response);
  const details = { status: response.status, code: problem.code, traceId: problem.traceId };
  if (response.status === 400) {
    throw new ChatRequestError("bad_request", badRequestMessage(problem), details);
  }
  if (response.status === 503) {
    throw new ChatRequestError(
      "unavailable",
      "답변 서비스를 일시적으로 사용할 수 없어요. 잠시 후 다시 시도해 주세요.",
      details,
    );
  }
  throw new ChatRequestError("server", "요청을 처리하지 못했어요. 잠시 후 다시 시도해 주세요.", details);
}

async function readProblem(response) {
  try {
    return await response.json();
  } catch {
    return {};
  }
}

function badRequestMessage(problem) {
  if (problem.code === "VALIDATION_FAILED") {
    return "질문을 처리할 수 없어요. 질문 내용을 확인해 주세요.";
  }
  // QUERY_FILTER_CONFLICT and similar errors carry a message written for students.
  return problem.message || problem.detail || "질문을 처리할 수 없어요. 질문 내용을 확인해 주세요.";
}
