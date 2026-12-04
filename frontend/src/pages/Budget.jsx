import React, { useEffect, useState } from "react";
import { api } from "../api";

function deltaClass(d) {
  return d > 0 ? "ok" : d < 0 ? "bad" : "muted";
}

export default function Budget() {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const load = () => api("/预算").then(setData).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  const reset = async () => {
    setErr("");
    try {
      await api("/预算/重置", { method: "POST", body: "{}" });
      window.dispatchEvent(new Event("tc:board-changed"));
      await load();
    } catch (e) {
      setErr(String(e.message || e));
    }
  };
  const left = data?.余量 ?? 0;
  const cap = data?.上限 ?? 1;
  const pct = Math.max(0, Math.min(100, (left / cap) * 100));
  const merged = data?.听法 === "merged";
  return (
    <div>
      <h1>预算</h1>
      <p className="lead">
        热预算点数，按当前板芯独立成账。档位允许写但点数不够时，许写仍应失败。
        <span className="stamp-inline">拓印：{data?.拓印 ?? "-"}</span>
      </p>
      {err && <div className="err">{err}</div>}

      <div className={`card attribution-card ${merged ? "mode-merged-card" : "mode-attached-card"}`}>
        <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
          <h2 style={{ margin: 0 }}>当前账袋 · {data?.名称 ?? "-"}（#{data?.板芯号 ?? "-"}）</h2>
          <span className={`chip mode-chip ${merged ? "mode-merged" : "mode-attached"}`}>
            听法 · {data?.听法名 ?? "-"}
          </span>
        </div>
        <div className="metric" style={{ marginTop: 8 }}>{left} / {cap}</div>
        <div className="bar" style={{ marginTop: 10 }}><i style={{ width: `${pct}%` }} /></div>
        <div className="muted" style={{ marginTop: 8 }}>
          账袋名：<b className="ink">{data?.账袋 ?? "-"}</b>
          {data?.账签 ? <> · 签：<b className="ink">{data.账签}</b></> : null}
        </div>
        <div className="attribution-note">{data?.归属说明}</div>
        {!merged && (
          <div className="muted" style={{ marginTop: 6 }}>
            本页只核当前板芯账袋；其它芯的余量数字不出现在本页（跨芯对拍请去「板芯 / 对账」）。
          </div>
        )}
        <div className="row">
          <button className="primary" onClick={reset}>重置预算</button>
          <button onClick={load}>刷新</button>
        </div>
      </div>

      {merged && (data?.转记?.length ?? 0) > 0 && (
        <div className="card" style={{ marginTop: 12 }}>
          <h2>合并 / 转记旁证（本芯相关）</h2>
          <table>
            <thead><tr><th>转记号</th><th>从</th><th>到</th><th>点数</th><th>时间</th></tr></thead>
            <tbody>
              {data.转记.map((t) => (
                <tr key={t.id}>
                  <td>#{t.id}</td>
                  <td>{t.from拓印}</td>
                  <td>{t.to拓印}</td>
                  <td className="ok">+{t.amount}</td>
                  <td>{t.at}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="card" style={{ marginTop: 12 }}>
        <h2>预算变动账（逐笔对拍）</h2>
        <table>
          <thead><tr><th>时间</th><th>种类</th><th>变动</th><th>余额后</th><th>备注</th></tr></thead>
          <tbody>
            {(data?.变动 || []).slice().reverse().map((m) => (
              <tr key={m.id}>
                <td>{m.at}</td>
                <td>{m.kind}</td>
                <td className={deltaClass(m.delta)}>{m.delta > 0 ? `+${m.delta}` : m.delta}</td>
                <td>{m.balance_after}</td>
                <td className="muted">{m.ref || ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
