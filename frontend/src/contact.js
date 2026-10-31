// A hand-off to a person when the chatbot cannot help. The number is the university's published main
// line; department numbers are not written here because they change and must come from the registered
// phone directory document.
export const SCHOOL_PHONE = "031-379-0114";
export const SCHOOL_PHONE_LABEL = "한신대학교 대표번호";
// The 교내 전화번호 page registered as the phone directory document's official source (migration V7).
export const PHONE_DIRECTORY_URL = "https://www.hs.ac.kr/kor/4986/subview.do";

// Similar questions are counted instead of identical ones: a student who did not get the answer they
// wanted usually rephrases ("휴학 신청 기간" → "휴학 언제까지 해요?") rather than retyping.
export const REPEAT_THRESHOLD = 3;
const SIMILARITY_THRESHOLD = 0.5;
// Words that appear in almost every question and say nothing about its topic.
const STOP_WORDS =
  /학교|한신대학교|한신대|우리|신청|기간|언제|까지|부터|알려|주세요|줘요|줘|어떻게|하나요|되나요|돼요|해요|있나요|있어요|인가요|예요|이에요|가능|방법|절차|뭐|몇|좀|요|의|은|는|이|가|을|를|에|도/g;

function normalize(text) {
  return text.normalize("NFKC").toLowerCase().replace(/[\s\p{P}\p{S}]+/gu, "").replace(STOP_WORDS, "");
}

function longestCommonHangul(a, b) {
  let best = 0;
  for (let i = 0; i < a.length; i += 1) {
    for (let j = 0; j < b.length; j += 1) {
      let length = 0;
      while (
        i + length < a.length &&
        j + length < b.length &&
        a[i + length] === b[j + length] &&
        /[가-힣]/.test(a[i + length])
      ) {
        length += 1;
      }
      best = Math.max(best, length);
    }
  }
  return best;
}

function bigrams(text) {
  const normalized = normalize(text);
  const grams = new Map();
  for (let i = 0; i + 1 < normalized.length; i += 1) {
    const gram = normalized.slice(i, i + 2);
    grams.set(gram, (grams.get(gram) ?? 0) + 1);
  }
  return { normalized, grams };
}

/** Dice coefficient over character bigrams after stop words are removed. */
export function similarity(a, b) {
  const left = bigrams(a);
  const right = bigrams(b);
  if (left.normalized.length < 2 || right.normalized.length < 2) {
    return left.normalized === right.normalized ? 1 : 0;
  }
  let shared = 0;
  for (const [gram, count] of left.grams) {
    shared += Math.min(count, right.grams.get(gram) ?? 0);
  }
  const total = left.normalized.length - 1 + right.normalized.length - 1;
  return (2 * shared) / total;
}

/**
 * Two questions count as the same when their wording overlaps, or when they share a topic word
 * (two or more Hangul syllables once stop words are gone): "휴학 신청 기간" and "휴학 언제까지 해요?"
 * share only "휴학", which is what the student is still asking about.
 */
export function isSimilar(a, b) {
  if (similarity(a, b) >= SIMILARITY_THRESHOLD) return true;
  return longestCommonHangul(normalize(a), normalize(b)) >= 2;
}

function isAssistant(message) {
  return message.role === "assistant" && message.kind !== "error" && !message.demo;
}

/**
 * Decides whether to show the contact hand-off under a new assistant message.
 * Returns "insufficient" when the documents had no answer (shown immediately, there is nowhere else to
 * go), "repeated" when the student keeps asking the same thing or keeps being asked for details,
 * or null.
 *
 * `history` is the conversation before the new message, ending with the user's question that produced
 * it. User messages carry `followUp: true` when they answered a clarification instead of asking anew.
 */
export function contactReason(history, result) {
  if (result.status === "INSUFFICIENT_EVIDENCE") return "insufficient";

  if (result.status === "NEEDS_CLARIFICATION") {
    // Consecutive clarifications on the same question; a fresh question ends the streak.
    let streak = 1;
    for (let i = history.length - 1; i >= 0; i -= 1) {
      const message = history[i];
      if (message.role === "user") {
        if (!message.followUp) break;
      } else if (isAssistant(message) && message.status === "NEEDS_CLARIFICATION") {
        streak += 1;
      } else {
        break;
      }
    }
    return streak >= REPEAT_THRESHOLD ? "repeated" : null;
  }

  const questions = history.filter((message) => message.role === "user" && !message.followUp);
  const latest = questions.at(-1);
  if (!latest) return null;
  const recent = questions.slice(-REPEAT_THRESHOLD);
  if (recent.length < REPEAT_THRESHOLD) return null;
  const allSimilar = recent.slice(0, -1).every((question) => isSimilar(question.text, latest.text));
  return allSimilar ? "repeated" : null;
}
