import { createContext, useCallback, useContext, useState } from 'react';
import { AlertTriangle, CheckCircle2, Info, Loader2, X } from 'lucide-react';

export const fmtDate = (d) =>
  d ? new Date(d).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' }) : '—';
export const fmtNum = (n) => (n == null ? '—' : Number(n).toLocaleString('fr-FR'));

const TONES = {
  queued: 'gray', running: 'blue', done: 'green', partial: 'amber', failed: 'red', cancelled: 'gray',
  stable: 'green', experimental: 'amber', disabled: 'gray',
  clear: 'green', listed: 'red', unknown: 'gray',
  pending: 'gray', format_ok: 'blue', lookup_ok: 'green', format_ko: 'red', lookup_ko: 'red',
  skipped: 'gray', stale: 'amber',
  mobile: 'blue', fixed: 'gray', voip: 'amber', tollfree: 'amber', premium: 'red',
};

export function Badge({ tone, children }) {
  return <span className={`badge ${tone || TONES[children] || 'gray'}`}>{children}</span>;
}

/* ------------------------------ Toasts ------------------------------ */
const ToastCtx = createContext(() => {});
export const useToast = () => useContext(ToastCtx);

export function ToastProvider({ children }) {
  const [items, setItems] = useState([]);
  const push = useCallback((msg, type = 'info') => {
    const id = Math.random();
    setItems((i) => [...i, { id, msg, type }]);
    setTimeout(() => setItems((i) => i.filter((x) => x.id !== id)), 5000);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toasts">
        {items.map((t) => (
          <div key={t.id} className={`toast ${t.type}`}>
            {t.type === 'error' ? <AlertTriangle size={16} /> : t.type === 'success' ? <CheckCircle2 size={16} /> : <Info size={16} />}
            <span>{t.msg}</span>
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

/* ------------------------------ Éléments ------------------------------ */
export function Btn({ variant = 'primary', loading, icon: Icon, children, className = '', ...p }) {
  return (
    <button {...p} disabled={p.disabled || loading} className={`btn ${variant} ${className}`}>
      {loading ? <Loader2 size={15} className="spin" /> : Icon && <Icon size={15} />}
      {children}
    </button>
  );
}

export function Card({ title, actions, children, className = '' }) {
  return (
    <div className={`card ${className}`}>
      {(title || actions) && (
        <div className="card-head">
          <h2>{title}</h2>
          <div className="row wrap" style={{ flex: 'none' }}>{actions}</div>
        </div>
      )}
      {children}
    </div>
  );
}

export function PageHead({ title, subtitle, actions }) {
  return (
    <div className="page-head">
      <div><h1>{title}</h1>{subtitle && <p>{subtitle}</p>}</div>
      <div className="row" style={{ flex: 'none' }}>{actions}</div>
    </div>
  );
}

export function Field({ label, hint, children }) {
  return (
    <div className="field">
      {label && <label>{label}</label>}
      {children}
      {hint && <small>{hint}</small>}
    </div>
  );
}

export function Stat({ icon: Icon, label, value }) {
  return (
    <Card>
      <div className="stat">
        <div className="ic"><Icon size={20} /></div>
        <div><b>{value}</b><small>{label}</small></div>
      </div>
    </Card>
  );
}

export function Progress({ value }) {
  return <div className="bar"><div style={{ width: `${Math.max(0, Math.min(100, value))}%` }} /></div>;
}

export const Empty = ({ children }) => <div className="empty">{children}</div>;
export const Spinner = () => <div className="empty"><Loader2 className="spin" /></div>;

export function ErrorBox({ error }) {
  if (!error) return null;
  return <div className="alert err"><AlertTriangle size={16} /><div>{error.message}</div></div>;
}

export function Toggle({ label, checked, onChange }) {
  return (
    <label className="switch">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <i /><span>{label}</span>
    </label>
  );
}

export function Chips({ options, value, onChange }) {
  const toggle = (o) => onChange(value.includes(o) ? value.filter((x) => x !== o) : [...value, o]);
  return (
    <div className="chips">
      {options.map((o) => (
        <button type="button" key={o} className={`chip ${value.includes(o) ? 'on' : ''}`} onClick={() => toggle(o)}>{o}</button>
      ))}
    </div>
  );
}

export function TagInput({ value, onChange, placeholder, validate }) {
  const [txt, setTxt] = useState('');
  const commit = () => {
    const parts = txt.split(/[,;\n]/).map((s) => s.trim()).filter(Boolean);
    if (parts.length) onChange([...new Set([...value, ...parts])]);
    setTxt('');
  };
  return (
    <div className="tags">
      {value.map((v) => (
        <span key={v} className={`tag ${validate && !validate(v) ? 'bad' : ''}`}>
          {v}
          <button type="button" onClick={() => onChange(value.filter((x) => x !== v))}><X size={12} /></button>
        </span>
      ))}
      <input
        value={txt}
        placeholder={value.length ? '' : placeholder}
        onChange={(e) => setTxt(e.target.value)}
        onBlur={commit}
        onPaste={(e) => {
          const t = e.clipboardData.getData('text');
          if (/[,;\n]/.test(t)) { e.preventDefault(); setTxt(t); setTimeout(commit, 0); }
        }}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ',') { e.preventDefault(); commit(); }
          else if (e.key === 'Backspace' && !txt && value.length) onChange(value.slice(0, -1));
        }}
      />
    </div>
  );
}

export function Drawer({ open, onClose, title, children }) {
  if (!open) return null;
  return (
    <div className="drawer-bg" onClick={onClose}>
      <div className="drawer" onClick={(e) => e.stopPropagation()}>
        <div className="card-head">
          <h1 style={{ fontSize: 18 }}>{title}</h1>
          <Btn variant="ghost" className="sm" onClick={onClose}><X size={14} /></Btn>
        </div>
        {children}
      </div>
    </div>
  );
}