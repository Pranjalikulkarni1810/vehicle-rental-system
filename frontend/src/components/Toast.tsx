// Tiny toast system: any module can call showToast(); <Toaster/> renders them.
import { useEffect, useState } from "react";

type Kind = "error" | "success" | "info";
interface ToastItem {
  id: number;
  text: string;
  kind: Kind;
}

let listeners: ((t: ToastItem) => void)[] = [];
let nextId = 1;

export function showToast(text: string, kind: Kind = "info"): void {
  const item = { id: nextId++, text, kind };
  listeners.forEach((l) => l(item));
}

const STYLES: Record<Kind, string> = {
  error: "bg-rose-600",
  success: "bg-emerald-600",
  info: "bg-slate-800",
};

export function Toaster() {
  const [items, setItems] = useState<ToastItem[]>([]);
  useEffect(() => {
    const add = (t: ToastItem) => {
      setItems((prev) => [...prev, t]);
      setTimeout(() => setItems((prev) => prev.filter((p) => p.id !== t.id)), 5000);
    };
    listeners.push(add);
    return () => {
      listeners = listeners.filter((l) => l !== add);
    };
  }, []);
  return (
    <div className="fixed bottom-4 right-4 z-50 flex max-w-sm flex-col gap-2" role="status" aria-live="polite">
      {items.map((t) => (
        <div key={t.id} className={`${STYLES[t.kind]} rounded-lg px-4 py-3 text-sm text-white shadow-lg`}>
          <span className="mr-1 font-semibold">{t.kind === "error" ? "Error:" : t.kind === "success" ? "Done:" : ""}</span>
          {t.text}
        </div>
      ))}
    </div>
  );
}
