import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../api';
import { Badge, Card, Chips, Empty, ErrorBox, PageHead, Progress, Spinner } from '../components/ui';

export default function Sources() {
  const q = useQuery({ queryKey: ['sources'], queryFn: api.sources });
  const [status, setStatus] = useState([]);
  const [text, setText] = useState('');
  const rows = (q.data || []).filter(
    (s) => (!status.length || status.includes(s.status)) && (!text || (s.slug + s.display_name).toLowerCase().includes(text.toLowerCase()))
  );
  return (
    <div className="page">
      <PageHead title="Sources" subtitle="Fournisseurs de données, fiabilité et capacités" />
      <Card>
        <div className="row wrap">
          <input style={{ maxWidth: 280 }} placeholder="Filtrer…" value={text} onChange={(e) => setText(e.target.value)} />
          <div style={{ flex: 'none' }}><Chips options={['stable', 'experimental', 'disabled']} value={status} onChange={setStatus} /></div>
        </div>
      </Card>
      <Card className="mt">
        <ErrorBox error={q.error} />
        {q.isLoading ? <Spinner /> : !rows.length ? <Empty>Aucune source</Empty> : (
          <div className="tw">
            <table>
              <thead><tr><th>Source</th><th>Famille</th><th>Statut</th><th>Fiabilité tél.</th><th>Capacités</th><th>Remarque</th></tr></thead>
              <tbody>
                {rows.map((s) => (
                  <tr key={s.slug}>
                    <td><b>{s.display_name}</b><br /><small className="muted">{s.slug}</small></td>
                    <td>{s.family}</td>
                    <td><Badge>{s.status}</Badge></td>
                    <td style={{ minWidth: 120 }}>{Math.round(s.phone_reliability * 100)} %<Progress value={s.phone_reliability * 100} /></td>
                    <td>{(s.capabilities || []).map((c) => <span key={c} className="tag" style={{ marginRight: 4 }}>{c}</span>)}</td>
                    <td className="muted">{s.disabled_reason || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}