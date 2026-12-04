import React, { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";

/**
 * 全局板芯拓印旁读条：每个页面都能看到“当前板芯号·名 / 归属听法 / 档位 / 最高温 / 预算余”。
 * 切板后 Board/Budget 页会派发 tc:board-changed 立即刷新；否则 5s 轮询。
 * 它只做旁读，不参与任何归属计算——预算归属只跟后端账房走。
 */
export default function BoardStampBar() {
  const [stamp, setStamp] = useState(null);
  const [read, setRead] = useState(null);
  const [offline, setOffline] = useState(false);
  const timer = useRef(null);

  const refresh = async () => {
    try {
      const [cur, verify] = await Promise.all([
        api("/板芯/当前"),
        api("/烫核"),
      ]);
      setStamp(cur);
      setRead(verify);
      setOffline(false);
    } catch {
      setOffline(true);
    }
  };

  useEffect(() => {
    refresh();
    timer.current = setInterval(refresh, 5000);
    const onChanged = () => refresh();
    window.addEventListener("tc:board-changed", onChanged);
    return () => {
      clearInterval(timer.current);
      window.removeEventListener("tc:board-changed", onChanged);
    };
  }, []);

  const left = read?.预算?.[0];
  const cap = read?.预算?.[1];
  const mode = stamp?.听法 || "attached";

  return (
    <div className={`stampbar ${offline ? "offline" : ""}`} data-testid="board-stamp-bar">
      <span className="chip stamp-chip" title="切前切后当前板芯号拓印">
        <span className="dot" />
        <b>{stamp?.拓印 ?? "拓印读取中…"}</b>
      </span>
      <span className={`chip mode-chip ${mode === "merged" ? "mode-merged" : "mode-attached"}`} title="预算归属听法（一次只听一种）">
        听法 · {stamp?.听法名 ?? (mode === "merged" ? "视图合并" : "仍属主芯")}
      </span>
      <span className="chip side-chip">档 · {read?.档位 ?? "-"}</span>
      <span className="chip side-chip">温 · {read?.最高 != null ? Number(read.最高).toFixed(1) : "-"}℃</span>
      <span className="chip side-chip">
        预算 · {left != null ? `${left}/${cap}` : "-"}
      </span>
      {offline && <span className="chip err-chip">后端不可达</span>}
      <Link className="stamp-link" to="/board">板芯 / 对账 →</Link>
    </div>
  );
}
