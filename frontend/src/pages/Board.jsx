import React, { useEffect, useState } from "react";
import { api } from "../api";

const MODES = [
  {
    值: "attached",
    名: "仍属主芯",
    说明: "余量永远归属本芯；切板只换拓印，副芯预算不含主芯数字，切回原样可核。",
  },
  {
    值: "merged",
    名: "视图合并",
    说明: "切走时被切板余量全额并入当前板芯可核总和并写转记；源板清零留痕。",
  },
];

export default function Board() {
  const [recon, setRecon] = useState(null);
  const [pending, setPending] = useState(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);

  const load = async () => {
    try {
      const [r, p] = await Promise.all([api("/对账"), api("/板芯/切换/在途")]);
      setRecon(r);
      setPending(p.在途);
    } catch (e) {
      setErr(String(e.message || e));
    }
  };
  useEffect(() => { load(); }, []);

  const flash = (text) => {
    setMsg(text);
    window.dispatchEvent(new Event("tc:board-changed"));
    load();
    window.setTimeout(() => setMsg(""), 4000);
  };

  const act = async (fn, okText) => {
    setErr("");
    setBusy(true);
    try {
      await fn();
      flash(okText);
    } catch (e) {
      setErr(String(e.message || e));
    } finally {
      setBusy(false);
    }
  };

  const switchTo = (id) => act(() => api("/板芯/切换", { method: "POST", body: JSON.stringify({ board_id: id }) }),
    `已切到 #${id}`);
  const prepareHalf = (id) => act(() => api("/板芯/切换/预备", { method: "POST", body: JSON.stringify({ board_id: id }) }),
    `半截切换已掐在「未确认」（意向见下）`);
  const confirmIntent = (id) => act(() => api("/板芯/切换/确认", { method: "POST", body: JSON.stringify({ id }) }),
    "意向已确认，切换完成");
  const abortIntent = (id) => act(() => api("/板芯/切换/中止", { method: "POST", body: JSON.stringify({ id }) }),
    "半截切换已中止，两芯预算未动");
  const setMode = (mode) => act(() => api("/归属策略", { method: "POST", body: JSON.stringify({ mode }) }),
    `归属听法已设为「${MODES.find((m) => m.值 === mode)?.名}」（一次只听一种）`);

  const mode = recon?.听法 || "attached";
  const acc = recon?.账 || [];

  return (
    <div>
      <h1>板芯</h1>
      <p className="lead">主芯副芯各有探温、档位与预算账袋。切换当前板芯后，其它页跟当前板；本页同时是预算余量对拍区。</p>
      {err && <div className="err">{err}</div>}
      {msg && <div className="ok" style={{ marginBottom: 8 }}>{msg}</div>}

      <div className="card policy-card">
        <h2>预算归属听法（全局唯一，切换轮次不翻听）</h2>
        <div className="row">
          {MODES.map((m) => (
            <button
              key={m.值}
              className={mode === m.值 ? "primary" : ""}
              disabled={busy}
              onClick={() => setMode(m.值)}
              title={m.说明}
            >
              {mode === m.值 ? "● " : ""}{m.名}
            </button>
          ))}
          <span className="muted" style={{ alignSelf: "center" }}>{recon?.说明}</span>
        </div>
      </div>

      {pending && (
        <div className="card intent-banner" data-testid="pending-intent">
          <h2>半截切换 · 掐在未确认（意向 #{pending.id}）</h2>
          <div className="metric" style={{ fontSize: 20 }}>
            {pending.from_board_id ? `#${pending.from_board_id}` : "无"} → #{pending.to_board_id}
            <span className="muted"> · {pending.phase} · 听法 {pending.mode}</span>
          </div>
          <div className="muted" style={{ margin: "6px 0" }}>
            预备阶段不翻活动板、不动预算。可确认完成切换，或中止（两芯预算同回切前）。
          </div>
          <div className="row">
            <button className="primary" disabled={busy} onClick={() => confirmIntent(pending.id)}>确认切换</button>
            <button disabled={busy} onClick={() => abortIntent(pending.id)}>中止半截切换</button>
          </div>
        </div>
      )}

      <div className="grid" style={{ marginTop: 12 }}>
        {acc.map((b) => (
          <div className={`card board-card ${b.active === "是" ? "is-active" : ""}`} key={b.board_id} data-board={b.board_id}>
            <h2>{b.name} <span className="stamp-inline">{b.拓印}</span></h2>
            <div className="metric">{b.active === "是" ? "当前板芯" : "待命"}</div>
            <div className="board-budget">
              <span className="muted">预算余量</span>
              <b className="ink">{b.余量} / {b.上限}</b>
              <span className="muted">账袋 {b.账袋}{b.账签 ? ` · 签${b.账签}` : ""}</span>
            </div>
            {(b.转入合计 || b.转出合计) && (
              <div className="muted" style={{ marginTop: 4 }}>
                合并痕迹：转入 {b.转入合计} · 转出 {b.转出合计}
              </div>
            )}
            <div className="row">
              <button className="primary" disabled={b.active === "是" || busy} onClick={() => switchTo(b.board_id)}>
                切到此芯
              </button>
              <button disabled={busy} onClick={() => prepareHalf(b.board_id)}>预备半截切换</button>
            </div>
          </div>
        ))}
      </div>

      <div className="card" style={{ marginTop: 12 }}>
        <h2>预算余量区对拍（跨芯审计面，不替代各芯预算视图）</h2>
        <div className="conservation">
          <span className="chip mode-chip mode-attached">两芯余量合计：{recon?.守恒?.两芯余量合计 ?? "-"}</span>
          <span className="muted">{recon?.守恒?.说明}</span>
        </div>
        <table style={{ marginTop: 8 }}>
          <thead><tr><th>板芯号</th><th>名称</th><th>状态</th><th>余量</th><th>上限</th><th>账袋</th><th>转入</th><th>转出</th></tr></thead>
          <tbody>
            {acc.map((b) => (
              <tr key={b.board_id}>
                <td>#{b.board_id}</td>
                <td>{b.name}</td>
                <td>{b.active === "是" ? "当前" : "待命"}</td>
                <td><b className="ink">{b.余量}</b></td>
                <td>{b.上限}</td>
                <td>{b.账袋}{b.账签 ? `（${b.账签}）` : ""}</td>
                <td className="ok">{b.转入合计 || ""}</td>
                <td className="bad">{b.转出合计 || ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {(recon?.转记?.length ?? 0) > 0 && (
        <div className="card" style={{ marginTop: 12 }}>
          <h2>转记旁证（视图合并）</h2>
          <table>
            <thead><tr><th>#</th><th>从拓印</th><th>到拓印</th><th>点数</th><th>听法</th><th>时间</th></tr></thead>
            <tbody>
              {recon.转记.map((t) => (
                <tr key={t.id}>
                  <td>{t.id}</td><td>{t.from拓印}</td><td>{t.to拓印}</td>
                  <td className="ok">{t.amount}</td><td>{t.mode}</td><td>{t.at}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="card" style={{ marginTop: 12 }}>
        <h2>切板芯拓印流水（切前切后板芯号对拍）</h2>
        <table>
          <thead><tr><th>意向号</th><th>阶段</th><th>从</th><th>到</th><th>听法</th><th>切前余量</th><th>目标切前→切后</th><th>转记</th><th>时间</th></tr></thead>
          <tbody>
            {[...(recon?.切换拓印 || [])].reverse().map((s) => (
              <tr key={s.id}>
                <td>#{s.id}</td>
                <td><span className={`phase-tag phase-${s.phase}`}>{s.阶段 || s.phase}</span></td>
                <td>{s.from_board_id ? `#${s.from_board_id}` : "无"}</td>
                <td>#{s.to_board_id}</td>
                <td>{s.mode}</td>
                <td>{s.from_left ?? "-"}</td>
                <td>{s.to_left_before ?? "-"} → {s.to_left_after ?? "未执行"}</td>
                <td>{s.transfer_id ? `转记#${s.transfer_id}` : "—"}</td>
                <td>{s.at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="row"><button onClick={load}>刷新对账</button></div>
    </div>
  );
}
