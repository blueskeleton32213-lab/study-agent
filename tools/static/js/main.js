// 시작: 처음 화면 그리기 (맨 마지막에 불러온다)
renderHistory(); updateNav(); input.focus();
// 켜면 모든 과목 달력(계획표)부터. 자료 있는 과목이 없으면(처음 쓰는 사람) 질문하기 화면 그대로
loadState().then(() => { if (state?.subjects?.some(s => s.files.length)) openPlan(); });
