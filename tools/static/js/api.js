// 서버 호출 api() 와 인터넷 끊김 처리 (모바일 앱에선 여기서 서버 주소를 바꾼다)
// 인터넷이 없으면 AI CLI가 답 없이 재시도만 해서 무한 로딩 → 보내기 전에 막고, 답하는 중에 끊기면 멈춘다 (서버도 한 번 더 확인)
const OFFLINE = "인터넷에 연결되어 있지 않아요. 인터넷을 연결해서 사용해주세요.";
const AI_PATHS = ["/api/chat", "/api/quiz/generate", "/api/studio/generate", "/api/quiz/grade", "/api/quiz/websolve"];
const errText = (prefix, e) => e.message === OFFLINE ? OFFLINE : prefix + e.message;
addEventListener("offline", () => {
  fetch("/api/stop", { method: "POST", headers: { "X-Study-App": "1" }, body: "{}" }).catch(() => {});
  toast(OFFLINE, 4000);
});
async function api(path, opts = {}) {
  if (AI_PATHS.includes(path) && !navigator.onLine) throw new Error(OFFLINE);
  const res = await fetch(path, { ...opts, headers: { "X-Study-App": "1", ...(opts.headers || {}) } });
  if (!res.ok && !(opts.stream)) {
    let msg = res.statusText; try { msg = (await res.json()).error || msg; } catch {}
    throw new Error(msg);
  }
  return res;
}

// AI 답처럼 서버가 한 줄에 하나씩 흘려보내는 JSON 이벤트(NDJSON)를 읽어 onEvent(ev)로 넘긴다 (질문·질문 창·퀴즈·스튜디오·iClass 받기).
// 실패 응답이면 서버가 보낸 오류 문구로 throw, 빈 줄은 건너뛴다. 이벤트를 무시하려면 onEvent에서 return.
async function readEvents(res, onEvent) {
  if (!res.ok) { let m = res.statusText; try { m = (await res.json()).error; } catch {} throw new Error(m); }
  const reader = res.body.getReader(), dec = new TextDecoder(); let buf = "";
  for (;;) {
    const { value, done } = await reader.read();  // eslint-disable-line no-await-in-loop -- 스트림은 조각을 차례로 읽어야 함
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i); buf = buf.slice(i + 1);
      if (line.trim()) onEvent(JSON.parse(line));  // eslint-disable-line no-restricted-syntax -- 줄마다 다른 이벤트
    }
  }
}
