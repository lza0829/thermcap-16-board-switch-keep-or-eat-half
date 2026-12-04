import React, { useEffect, useState } from "react";
import { api } from "../api";

const TIERS = ["全速", "降频", "只读", "停写"];

export default function Tier() {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const load = () => api("/档位").then(setData).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  const setManual = async (t) => {
    setErr("");
    try {
      await api("/档位/手动", { method: "POST", body: JSON.stringify({ tier: t }) });
      window.dispatchEvent(new Event("tc:board-changed"));
      await load();
    } catch (e) {
      setErr(String(e.message || e));
    }
  };
  const tier = data?.档位 ?? "";
  return (
    <div>
      <h1>档位</h1>
      <p className="lead">全速、降频、只读、停写。档位只作当前板芯的旁读与写闸门，预算归属不跟档名走；手动改档在温规未冻结时可做。
        <span className="stamp-inline">拓印：{data?.拓印 ?? "-"}</span>
      </p>
      {err && <div className="err">{err}</div>}
      <div className="card">
        <h2>当前档位（板芯 #{data?.板芯 ?? "-"}）</h2>
        <div className="metric">{tier || "-"}</div>
      </div>
      <div className="row">
        {TIERS.map((t) => (
          <button key={t} className={t === tier ? "primary" : ""} onClick={() => setManual(t)}>{t}</button>
        ))}
        <button onClick={load}>刷新</button>
      </div>
    </div>
  );
}
