import { useEffect, useId, useRef, useState } from "react";
import { ChatRequestError, SLOW_ANSWER_MS, requestAnswer } from "./api/chat.js";
import { PHONE_DIRECTORY_URL, SCHOOL_PHONE, SCHOOL_PHONE_LABEL, contactReason } from "./contact.js";

// Demo answers are for designing the screen without a backend. They are never shown unless this flag
// is set, because they are not grounded in the registered documents.
const DEMO_MODE = import.meta.env.VITE_DEMO_MODE === "true";

const MISSING_FIELD_HINTS = {
  department: "학과 (예: 컴퓨터공학부, 사복)",
  admissionYear: "입학 연도 (예: 21학번)",
  weeklySessions: "주당 수업 횟수",
  linkTarget: "찾으려는 기관이나 페이지 이름 (예: SW중심사업단, IPP사업단)",
};

const ERROR_TITLES = {
  timeout: "응답 시간 초과",
  network: "연결 오류",
  bad_request: "질문을 처리할 수 없음",
  unavailable: "서비스 일시 중단",
  server: "서버 오류",
};

const EXAMPLE_QUESTIONS = [
  "일반휴학은 최대 몇 학기까지 가능한가요?",
  "2023학번 졸업학점을 알려주세요",
  "성적 이의신청은 어떻게 하나요?",
];

const STUDENT_LIFE_GUIDE_SOURCE_URL = "https://www.hs.ac.kr/bbs/kor/24/153131/artclView.do";

function SparkleIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 32 32">
      <path d="M16 3.5c.7 6.8 4.3 10.4 11 11-6.7.7-10.3 4.3-11 11-.7-6.7-4.3-10.3-11-11 6.7-.6 10.3-4.2 11-11Z" />
      <path d="M25.5 3c.2 2.2 1.4 3.4 3.5 3.5-2.1.2-3.3 1.4-3.5 3.5-.2-2.1-1.4-3.3-3.5-3.5 2.1-.1 3.3-1.3 3.5-3.5Z" />
    </svg>
  );
}

function CloseIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24">
      <path d="m6 6 12 12M18 6 6 18" />
    </svg>
  );
}

function SendIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24">
      <path d="m21 3-8.2 18-2.1-7.7L3 11.2 21 3Z" />
      <path d="m10.7 13.3 4.7-4.7" />
    </svg>
  );
}

function LinkIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 20 20">
      <path d="M7.7 12.3 12.3 7.7M6.1 14l-1 1a3 3 0 0 1-4.1-4.2l3-3a3 3 0 0 1 4.2 0M13.9 6l1-1A3 3 0 0 1 19 9.2l-3 3a3 3 0 0 1-4.2 0" />
    </svg>
  );
}

function PhoneIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 20 20">
      <path d="M4.2 2.8h3l1.5 3.7-1.9 1.3a9.3 9.3 0 0 0 5.4 5.4l1.3-1.9 3.7 1.5v3a1.6 1.6 0 0 1-1.7 1.6A14.4 14.4 0 0 1 2.6 4.5a1.6 1.6 0 0 1 1.6-1.7Z" />
    </svg>
  );
}

function BotAvatar({ small = false }) {
  return (
    <span className={`bot-avatar${small ? " bot-avatar--small" : ""}`} aria-hidden="true">
      <SparkleIcon />
    </span>
  );
}

function SourceCard({ source }) {
  const guidePdf = source.sourceUrl === STUDENT_LIFE_GUIDE_SOURCE_URL;
  const href = guidePdf
    ? `/api/documents/2026-student-life-guide.pdf#page=${source.pageStart}`
    : source.sourceUrl;
  const pageLabel =
    source.pageStart === source.pageEnd
      ? `${source.pageStart}쪽`
      : `${source.pageStart}–${source.pageEnd}쪽`;

  const content = (
    <>
      <span className="source-card__icon">
        <LinkIcon />
      </span>
      <span>
        <strong>{source.document}</strong>
        <small>{guidePdf ? `PDF · ${pageLabel}에서 확인` : `${pageLabel}에서 확인`}</small>
      </span>
      <span className="source-card__arrow" aria-hidden="true">↗</span>
    </>
  );

  return href ? (
    <a className="source-card" href={href} target="_blank" rel="noreferrer">
      {content}
    </a>
  ) : (
    <div className="source-card">{content}</div>
  );
}

function OfficialLinkCard({ link }) {
  return (
    <a className="source-card official-link-card" href={link.url} target="_blank" rel="noopener noreferrer">
      <span className="source-card__icon"><LinkIcon /></span>
      <span><strong>{link.title}</strong><small>공식 페이지 · 바로가기</small></span>
      <span className="source-card__arrow" aria-hidden="true">↗</span>
    </a>
  );
}

const CONTACT_LEADS = {
  insufficient: "학교에 직접 문의해 보세요.",
  repeated: "원하는 답을 찾지 못하셨나요? 학교에 직접 문의해 주세요.",
};

function ContactFallback({ reason }) {
  return (
    <div className="sources contact-fallback" role="note">
      <span className="contact-fallback__lead">{CONTACT_LEADS[reason]}</span>
      <a className="source-card contact-card" href={`tel:${SCHOOL_PHONE.replaceAll("-", "")}`}>
        <span className="source-card__icon"><PhoneIcon /></span>
        <span><strong>{SCHOOL_PHONE}</strong><small>{SCHOOL_PHONE_LABEL} · 전화 걸기</small></span>
        <span className="source-card__arrow" aria-hidden="true">↗</span>
      </a>
      <a className="source-card official-link-card" href={PHONE_DIRECTORY_URL} target="_blank" rel="noopener noreferrer">
        <span className="source-card__icon"><LinkIcon /></span>
        <span><strong>교내 전화번호 바로가기</strong><small>담당 부서 번호 · 공식 페이지</small></span>
        <span className="source-card__arrow" aria-hidden="true">↗</span>
      </a>
    </div>
  );
}

function Message({ message, isActiveClarification, isLoading, onChoose, onRetry, onStartNewQuestion }) {
  if (message.role === "user") {
    return <div className="message message--user">{message.text}</div>;
  }

  if (message.kind === "error") {
    return (
      <div className="assistant-message">
        <BotAvatar small />
        <div className="assistant-message__content">
          <div className="message message--assistant message--error" role="alert">
            <span className="message__label">{ERROR_TITLES[message.error.kind] ?? "오류"}</span>
            {message.text}
            {message.error.traceId && <small className="message__trace">문의 시 추적 ID: {message.error.traceId}</small>}
          </div>
          {message.retry && (
            <button className="message-action" type="button" onClick={() => onRetry(message)}>
              다시 시도
            </button>
          )}
        </div>
      </div>
    );
  }

  const statusClass = {
    INSUFFICIENT_EVIDENCE: " message--notice",
    NEEDS_CLARIFICATION: " message--clarify",
  }[message.status] ?? "";

  return (
    <div className="assistant-message">
      <BotAvatar small />
      <div className="assistant-message__content">
        <div className={`message message--assistant${statusClass}`}>
          {message.demo && <span className="message__label">데모 응답 · 실제 문서 검색 결과가 아닙니다</span>}
          {message.status === "INSUFFICIENT_EVIDENCE" && (
            <span className="message__label">공식 자료에서 찾지 못했어요</span>
          )}
          {message.status === "NEEDS_CLARIFICATION" && <span className="message__label">추가 정보가 필요해요</span>}
          {message.text}
          {message.status === "NEEDS_CLARIFICATION" && !message.choices?.length && message.missingFields?.length > 0 && (
            <ul className="missing-fields">
              {message.missingFields.map((field) => (
                <li key={field}>{MISSING_FIELD_HINTS[field] ?? field}</li>
              ))}
            </ul>
          )}
          {message.status === "INSUFFICIENT_EVIDENCE" && !message.links?.length && (
            <small className="message__hint">기관·학과·학번 등 필요한 이름과 조건을 구체적으로 적거나 공식 홈페이지를 확인해 주세요.</small>
          )}
        </div>
        {isActiveClarification && (
          <div className="clarify-actions">
            {message.choices?.length > 0 ? (
              <div className="clarification-choices" role="group" aria-label={message.missingFields?.includes("linkTarget") ? "공식 링크 대상 선택" : "추가 질문 선택지"}>
                {message.choices.map((choice, index) => (
                  <button
                    key={choice.value}
                    className={`clarification-choice${index > 1 ? " clarification-choice--secondary" : ""}`}
                    type="button"
                    disabled={isLoading}
                    onClick={() => onChoose(choice.value)}
                  >
                    {choice.label}
                  </button>
                ))}
              </div>
            ) : <small>답해 주시면 앞 질문에 이어서 찾아볼게요.</small>}
            <button className="message-action message-action--quiet" type="button" disabled={isLoading} onClick={onStartNewQuestion}>
              새 질문으로 묻기
            </button>
          </div>
        )}
        {message.sources?.length > 0 && (
          <div className="sources">
            <span className="sources__label">답변 근거</span>
            {message.sources.map((source, index) => (
              <SourceCard key={`${source.document}-${source.pageStart}-${index}`} source={source} />
            ))}
          </div>
        )}
        {message.links?.length > 0 && (
          <div className="sources official-links">
            <span className="sources__label">공식 바로가기</span>
            {message.links.map((link) => <OfficialLinkCard key={link.id} link={link} />)}
          </div>
        )}
        {message.contact && <ContactFallback reason={message.contact} />}
      </div>
    </div>
  );
}

function TypingIndicator() {
  const [isSlow, setIsSlow] = useState(false);

  useEffect(() => {
    const timeoutId = window.setTimeout(() => setIsSlow(true), SLOW_ANSWER_MS);
    return () => window.clearTimeout(timeoutId);
  }, []);

  return (
    <div className="assistant-message" role="status">
      <BotAvatar small />
      <div className="typing-indicator">
        <span className="typing-indicator__dots" aria-hidden="true">
          <span />
          <span />
          <span />
        </span>
        <span className="typing-indicator__text">
          {isSlow ? "답변이 평소보다 오래 걸리고 있어요. 조금만 기다려 주세요" : "공식 문서를 확인하고 있어요"}
        </span>
      </div>
    </div>
  );
}

function demoAnswer() {
  return {
    answer:
      "백엔드 서버에 연결되지 않아 데모 응답을 표시합니다. 서버를 실행하면 등록된 한신대학교 공식 문서를 검색해 근거와 함께 답변합니다.",
    status: "ANSWERED",
    sources: [],
  };
}

function placeholderFor(clarification) {
  if (!clarification) return "궁금한 내용을 입력해 주세요";
  const fields = clarification.missingFields ?? [];
  if (fields.includes("linkTarget")) return "예: SW중심사업단 또는 IPP사업단";
  if (fields.includes("weeklySessions")) return "위의 수업 횟수 버튼을 선택해 주세요";
  if (fields.includes("department") && fields.includes("admissionYear")) return "예: 사복 23학번";
  if (fields.includes("department")) return "학과를 알려주세요 (예: 컴퓨터공학부)";
  if (fields.includes("admissionYear")) return "학번을 알려주세요 (예: 21학번)";
  return "궁금한 내용을 입력해 주세요";
}

function createMessageId() {
  return `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

export default function App() {
  const [isOpen, setIsOpen] = useState(false);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [messages, setMessages] = useState([]);
  // The last NEEDS_CLARIFICATION state, sent back unchanged with the next question (SPEC 6.3).
  const [pendingClarification, setPendingClarification] = useState(null);
  const [clarificationMessageId, setClarificationMessageId] = useState(null);
  const inputRef = useRef(null);
  const requestInFlight = useRef(false);
  const messageEndRef = useRef(null);
  const titleId = useId();

  useEffect(() => {
    if (isOpen) {
      window.setTimeout(() => inputRef.current?.focus(), 180);
    }
  }, [isOpen]);

  useEffect(() => {
    messageEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, isLoading]);

  useEffect(() => {
    function handleEscape(event) {
      if (event.key === "Escape") setIsOpen(false);
    }
    window.addEventListener("keydown", handleEscape);
    return () => window.removeEventListener("keydown", handleEscape);
  }, []);

  async function sendMessage(question = input, { clarification = pendingClarification, isRetry = false } = {}) {
    const cleanQuestion = question.trim();
    if (!cleanQuestion || requestInFlight.current) return;
    requestInFlight.current = true;

    if (!isRetry) {
      setInput("");
      setMessages((current) => [
        ...current,
        // followUp marks an answer to a clarification, so repeat detection compares only real questions.
        { id: createMessageId(), role: "user", text: cleanQuestion, followUp: Boolean(clarification) },
      ]);
    }
    setIsLoading(true);

    try {
      const result = await requestAnswer({ question: cleanQuestion, clarification });
      const messageId = createMessageId();
      const needsClarification = result.status === "NEEDS_CLARIFICATION" && result.clarification;
      setPendingClarification(needsClarification ? result.clarification : null);
      setClarificationMessageId(needsClarification ? messageId : null);
      setMessages((current) => [
        ...current,
        {
          id: messageId,
          role: "assistant",
          text: result.answer,
          status: result.status,
          sources: result.sources ?? [],
          links: result.links ?? [],
          missingFields: result.clarification?.missingFields ?? [],
          choices: result.clarification?.choices ?? [],
          // Offer a person to call when the documents had no answer or the student keeps re-asking.
          contact: contactReason(current, result),
        },
      ]);
    } catch (error) {
      // The pending clarification is kept so that retrying continues the same question.
      const requestError = error instanceof ChatRequestError
        ? error
        : new ChatRequestError("server", "요청을 처리하지 못했어요. 잠시 후 다시 시도해 주세요.");
      const serverUnreachable = requestError.kind === "network" || requestError.kind === "timeout";
      if (DEMO_MODE && serverUnreachable) {
        const demo = demoAnswer();
        setMessages((current) => [
          ...current,
          { id: createMessageId(), role: "assistant", text: demo.answer, status: demo.status, sources: [], demo: true },
        ]);
      } else {
        setMessages((current) => [
          ...current,
          {
            id: createMessageId(),
            role: "assistant",
            kind: "error",
            text: requestError.message,
            error: { kind: requestError.kind, traceId: requestError.traceId },
            // A rejected question (400) will fail the same way again, so only transient errors retry.
            retry: requestError.kind === "bad_request" ? null : { question: cleanQuestion, clarification },
          },
        ]);
      }
    } finally {
      requestInFlight.current = false;
      setIsLoading(false);
    }
  }

  function retry(message) {
    setMessages((current) => current.filter((item) => item.id !== message.id));
    sendMessage(message.retry.question, { clarification: message.retry.clarification, isRetry: true });
  }

  function startNewQuestion() {
    setPendingClarification(null);
    setClarificationMessageId(null);
    inputRef.current?.focus();
  }

  function handleSubmit(event) {
    event.preventDefault();
    sendMessage();
  }

  return (
    <main className="site-shell">
      <h1 className="sr-only">한신대학교 홈페이지 학사안내 챗봇</h1>
      <img
        className="homepage-capture"
        src="/hsu-homepage.png"
        alt="한신대학교 홈페이지 화면"
      />
      <div className="capture-shade" aria-hidden="true" />

      <aside
        className={`chat-panel${isOpen ? " chat-panel--open" : ""}`}
        role="dialog"
        aria-modal="false"
        aria-labelledby={titleId}
        aria-hidden={!isOpen}
        inert={!isOpen}
      >
        <header className="chat-header">
          <div className="chat-header__identity">
            <BotAvatar />
            <div>
              <div className="chat-header__title-row">
                <h2 id={titleId}>한신가이드</h2>
                <span className="online-dot" aria-label="상담 가능" />
              </div>
              <p>한신대학교 학사안내 AI</p>
            </div>
          </div>
          <button className="icon-button" type="button" onClick={() => setIsOpen(false)} aria-label="채팅 닫기">
            <CloseIcon />
          </button>
        </header>

        <div className="chat-body">
          <div className="intro">
            <BotAvatar />
            <h3>안녕하세요! 👋</h3>
            <p>
              학사 일정부터 졸업요건까지,<br />
              한신대학교 생활에 필요한 정보를 물어보세요.
            </p>
            <span>공식 문서를 바탕으로 답변해 드려요.</span>
          </div>

          {messages.length === 0 && (
            <div className="suggestions" aria-label="추천 질문">
              {EXAMPLE_QUESTIONS.map((question) => (
                <button key={question} type="button" onClick={() => sendMessage(question)}>
                  <span>{question}</span>
                  <span aria-hidden="true">→</span>
                </button>
              ))}
            </div>
          )}

          <div className="message-list" aria-live="polite">
            {messages.map((message) => (
              <Message
                key={message.id}
                message={message}
                isActiveClarification={pendingClarification !== null && message.id === clarificationMessageId}
                isLoading={isLoading}
                onChoose={(value) => sendMessage(value)}
                onRetry={retry}
                onStartNewQuestion={startNewQuestion}
              />
            ))}
            {isLoading && <TypingIndicator />}
            <div ref={messageEndRef} />
          </div>
        </div>

        <footer className="chat-footer">
          <form className="chat-form" onSubmit={handleSubmit}>
            <label className="sr-only" htmlFor="chat-input">질문 입력</label>
            <input
              type="text"
              id="chat-input"
              ref={inputRef}
              maxLength="1000"
              placeholder={placeholderFor(pendingClarification)}
              value={input}
              onChange={(event) => setInput(event.target.value)}
            />
            <button type="submit" disabled={!input.trim() || isLoading} aria-label="질문 보내기">
              <SendIcon />
            </button>
          </form>
          <p>AI 답변은 부정확할 수 있어요. 중요한 내용은 출처를 확인해 주세요.</p>
        </footer>
      </aside>

      {!isOpen && (
        <div className="launcher-wrap">
          <span className="launcher-label">무엇이든 물어보세요!</span>
          <button
            className="chat-launcher"
            type="button"
            onClick={() => setIsOpen(true)}
            aria-label="한신가이드 채팅 열기"
            aria-expanded={isOpen}
          >
            <SparkleIcon />
            <span className="launcher-status" aria-hidden="true" />
          </button>
        </div>
      )}
    </main>
  );
}
