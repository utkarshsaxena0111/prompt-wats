import type { ReactNode } from 'react';
export function Kpi({ title, value, sub, icon }: { title: string; value: number; sub: string; icon: ReactNode }) {
  return (
    <div className="kpi">
      <div className="kpitop"><span>{title}</span><i aria-hidden="true">{icon}</i></div>
      <strong>{Number(value || 0).toLocaleString()}</strong>
      <small>{sub}</small>
    </div>
  );
}
