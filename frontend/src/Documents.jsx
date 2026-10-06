import { useEffect, useRef, useState } from "react";
import { listDocuments, reindexDocument, uploadDocument } from "./api/documents.js";
import "./documents.css";

const TYPES = {
  ACADEMIC_HANDBOOK: "학사편람", ACADEMIC_GUIDE: "학사 안내", REGULATION: "규정", CURRICULUM: "교육과정",
  NOTICE: "공지", GUIDE: "일반 안내", SCHOLARSHIP_GUIDE: "장학 안내", GRADUATION_REQUIREMENTS: "졸업학점표",
  MAJOR_GUIDE: "전공 안내", STUDENT_LIFE_GUIDE: "대학생활 안내", ADMISSION_GUIDE: "입학 안내",
  PHONE_DIRECTORY: "전화번호부",
};
const EMPTY = { title: "", documentType: "ACADEMIC_GUIDE", category: "학사", sourceUrl: "", department: "",
  academicYear: "", admissionYearFrom: "", admissionYearTo: "", effectiveFrom: "", effectiveTo: "", revision: "" };
const FAILURES = { EMBEDDING_UNAVAILABLE: "임베딩 서비스 일시 오류", DATABASE_UNAVAILABLE: "저장소 일시 오류",
  PDF_TEXT_UNAVAILABLE: "추출 가능한 텍스트 없음", PDF_TEXT_UNREADABLE: "PDF 글꼴·텍스트 판독 불가", INGESTION_FAILED: "문서 처리 실패" };

export default function Documents() {
  const [documents, setDocuments] = useState([]);
  const [metadata, setMetadata] = useState(EMPTY);
  const [file, setFile] = useState(null);
  const [retry, setRetry] = useState(null);
  const [reindex, setReindex] = useState(null);
  const [reindexType, setReindexType] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const fileRef = useRef(null);
  // Blocks a second submit before the disabled form re-renders (e.g. two submits in one event loop turn).
  const submitting = useRef(false);

  async function refresh(signal) {
    setLoading(true);
    try { setDocuments(await listDocuments(signal)); setListError(""); }
    catch (err) { if (err.name !== "AbortError") setListError("문서 목록을 불러오지 못했습니다. 서버 연결을 확인하고 새로고침해 주세요."); }
    finally { if (!signal?.aborted) setLoading(false); }
  }
  useEffect(() => {
    const controller = new AbortController();
    refresh(controller.signal);
    return () => controller.abort();
  }, []);
  useEffect(() => {
    if (!busy) return;
    const controller = new AbortController();
    const timer = setInterval(() => refresh(controller.signal), 5000);
    return () => { clearInterval(timer); controller.abort(); };
  }, [busy]);
  useEffect(() => {
    if (!busy) return;
    const warn = event => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [busy]);

  function clearFile() {
    setFile(null);
    if (fileRef.current) fileRef.current.value = "";
  }
  function selectRetry(document) {
    setReindex(null); setRetry(document); setError(""); setNotice(""); clearFile();
    fileRef.current?.focus();
  }
  // Reindexing a READY document is separate from retrying a failed one: the document stays searchable.
  function selectReindex(document) {
    setRetry(null); setReindex(document); setReindexType(document.documentType); setError(""); setNotice(""); clearFile();
    fileRef.current?.focus();
  }
  function cancelMode() {
    setRetry(null); setReindex(null); clearFile();
  }
  async function submit(event) {
    event.preventDefault();
    if (busy || !file || submitting.current) return;
    if (file.size > 20 * 1024 * 1024) { setError("PDF는 20MB 이하로 선택해 주세요."); return; }
    submitting.current = true; setBusy(true); setError(""); setNotice("");
    if (reindex) {
      try {
        const result = await reindexDocument({ id: reindex.id, file, documentType: reindexType });
        setNotice(`“${result.title}” 재색인 완료 · ${TYPES[reindexType] || reindexType} · ${result.pageCount}쪽, ${result.chunkCount}개 검색 조각`);
        setReindex(null);
      } catch (err) {
        setError(`${err.message} 기존 검색 조각은 그대로 유지됩니다.${err.traceId ? ` (추적 ID: ${err.traceId})` : ""}`);
      } finally { submitting.current = false; clearFile(); setBusy(false); await refresh(); }
      return;
    }
    try {
      const normalized = Object.fromEntries(Object.entries(metadata).map(([key, value]) => [key, value.trim() || null]));
      for (const key of ["academicYear", "admissionYearFrom", "admissionYearTo"]) {
        if (normalized[key] != null) normalized[key] = Number(normalized[key]);
      }
      const result = await uploadDocument({ file, metadata: normalized, retryId: retry?.id });
      setNotice(`“${result.title}” 처리 완료 · ${result.pageCount}쪽, ${result.chunkCount}개 검색 조각`);
      setFile(null); setRetry(null); setMetadata(EMPTY);
      if (fileRef.current) fileRef.current.value = "";
    } catch (err) { setError(`${err.message}${err.traceId ? ` (추적 ID: ${err.traceId})` : ""}`); }
    finally { submitting.current = false; setBusy(false); await refresh(); }
  }
  function field(name, label, options = {}) {
    return <label className="doc-field" key={name}>{label}
      <input {...options} value={metadata[name]} onChange={e => setMetadata(current => ({ ...current, [name]: e.target.value }))} />
    </label>;
  }

  return <main className="documents-page">
    <header className="documents-header"><div><a href="/">← 챗봇으로 돌아가기</a><h1>문서 관리</h1>
      <p>답변에 사용할 공식 PDF를 등록하고 처리 상태를 확인합니다.</p></div><span className="doc-count">{documents.filter(d => d.status === "READY").length}개 검색 가능</span></header>
    <div className="documents-layout">
      <section className="doc-card" aria-labelledby="upload-title">
        <h2 id="upload-title">{reindex ? "문서 재색인" : retry ? "문서 재처리" : "새 문서 등록"}</h2>
        {retry && <div className="doc-notice"><strong>{retry.title}</strong><p>원래 PDF를 다시 선택해 주세요. 등록된 적용 조건과 출처를 그대로 사용합니다.</p>
          <button type="button" disabled={busy} onClick={cancelMode}>새 문서 등록으로 전환</button></div>}
        {reindex && <div className="doc-notice"><strong>{reindex.title}</strong>
          <p>처음 등록한 것과 동일한 PDF를 선택해 주세요. 현재 처리 방식으로 검색 조각을 다시 만들고, 새 조각이 모두 준비된 뒤 한 번에 교체합니다.</p>
          <p>다른 PDF를 선택했거나 처리에 실패하면 기존 검색 조각과 상태가 그대로 유지됩니다.</p>
          <button type="button" disabled={busy} onClick={cancelMode}>재색인 취소</button></div>}
        <form onSubmit={submit}>
          <fieldset disabled={busy}>
            <label className="doc-field">PDF 파일 · 최대 20MB<input ref={fileRef} type="file" accept=".pdf,application/pdf" required onChange={e => setFile(e.target.files[0] || null)} /></label>
            {reindex && <label className="doc-field">문서 유형 (현재: {TYPES[reindex.documentType] || reindex.documentType})
              <select value={reindexType} onChange={e => setReindexType(e.target.value)}>{Object.entries(TYPES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>}
            {!retry && !reindex && <>
              {field("title", "문서 제목", { required: true, maxLength: 255 })}
              <div className="doc-fields"><label className="doc-field">문서 유형<select value={metadata.documentType} onChange={e => setMetadata(m => ({ ...m, documentType: e.target.value }))}>{Object.entries(TYPES).map(([value,label]) => <option key={value} value={value}>{label}</option>)}</select></label>
                {field("category", "분류", { required: true, maxLength: 100 })}</div>
              {field("sourceUrl", "공식 원본 URL", { type: "url", required: true, maxLength: 2048, placeholder: "https://www.hs.ac.kr/..." })}
              <details><summary>적용 대상과 기간 설정</summary><p className="doc-help">학년도는 문서의 기준 연도, 입학 연도는 규정이 적용되는 학번입니다. 공통 규정은 입학 연도를 비워 주세요.</p>
                <div className="doc-fields">{field("department", "학과 (공통이면 비움)", { maxLength: 200 })}{field("academicYear", "학년도", { type: "number", min: 1900, max: 2200 })}
                  {field("admissionYearFrom", "적용 입학 연도 시작", { type: "number", min: 1900, max: 2200 })}{field("admissionYearTo", "적용 입학 연도 끝", { type: "number", min: 1900, max: 2200 })}
                  {field("effectiveFrom", "시행 시작일", { type: "date" })}{field("effectiveTo", "시행 종료일", { type: "date" })}</div>
                {field("revision", "개정 식별자", { maxLength: 100 })}
              </details>
            </>}
            <button className="doc-primary" type="submit" disabled={busy || !file}>{busy ? (reindex ? "재색인하고 있습니다…" : "문서를 처리하고 있습니다…") : reindex ? "같은 PDF로 재색인" : retry ? "같은 PDF로 재처리" : "문서 등록"}</button>
          </fieldset>
        </form>
        {busy && <p role="status" className="doc-help">본문 추출과 검색 준비에 수 분이 걸릴 수 있습니다. 목록은 자동으로 갱신됩니다.</p>}
        {error && <p className="doc-error" role="alert">{error}</p>}
        {notice && <p className="doc-success" role="status">{notice}</p>}
      </section>
      <section className="doc-card" aria-labelledby="list-title">
        <div className="doc-list-heading"><h2 id="list-title">등록 문서</h2><button type="button" disabled={loading} onClick={() => refresh()}>{loading ? "불러오는 중…" : "새로고침"}</button></div>
        {listError && <p role="alert" className="doc-error">{listError}</p>}
        {!loading && !listError && documents.length === 0 && <p className="doc-empty">등록된 문서가 없습니다. 첫 PDF를 등록해 주세요.</p>}
        <ul className="doc-list">{documents.map(document => <li key={document.id}>
          <div className="doc-row-heading"><h3>{document.title}</h3><span className={`doc-badge doc-badge--${document.status.toLowerCase()}`}>{document.status === "READY" ? "검색 가능" : document.status === "FAILED" ? "처리 실패" : document.retryable ? "처리 중단" : "처리 중"}</span></div>
          <p>{TYPES[document.documentType] || document.documentType} · {document.chunkCount}개 검색 조각{document.academicYear ? ` · ${document.academicYear}학년도` : ""}</p>
          <p className="doc-help">{document.department || "전교 공통"} · {document.admissionYearFrom == null && document.admissionYearTo == null ? "문서 전체 학번 제한 없음 (본문별 조건 적용)" : `${document.admissionYearFrom ?? "이전"} ~ ${document.admissionYearTo ?? "이후"}학번`}</p>
          {document.failureReason && <p className="doc-error">{FAILURES[document.failureReason] || "문서 처리 중 오류가 발생했습니다."}</p>}
          {document.status === "PROCESSING" && <p className="doc-help">{document.retryable ? "30분 이상 완료되지 않았습니다. 같은 PDF로 다시 처리할 수 있습니다." : "완료된 문서만 답변 검색에 사용됩니다."}</p>}
          <div className="doc-row-actions"><a href={document.sourceUrl} target="_blank" rel="noreferrer">공식 출처 ↗</a>
            {document.retryable && <button type="button" disabled={busy} onClick={() => selectRetry(document)}>PDF 선택 후 재처리</button>}
            {document.status === "READY" && <button type="button" disabled={busy} onClick={() => selectReindex(document)}>PDF 선택 후 재색인</button>}</div>
        </li>)}</ul>
      </section>
    </div>
  </main>;
}
