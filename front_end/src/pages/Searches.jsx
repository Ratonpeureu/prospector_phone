import { useQuery } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../api';
import { Badge, Btn, Card, Empty, ErrorBox, PageHead, Progress, Spinner, fmtDate, fmtNum } from '../components/ui';

export default function Searches() {
  const nav = useNavigate();
  const q = useQuery({
    queryKey: ['searches'], queryFn: api.searches,
    refetchInterval: (query) => ((query.state.data || []).some((j) => ['running', 'queued'].includes(j.status)) ? 3000 : 15000),
  });
  return (
    <div className="page">
      <PageHead title="Recherches" subtitle="Historique et suivi en direct" actions={<Link to="/new"><Btn>Nouvelle recherche</Btn></Link>} />
      <ErrorBox error={q.error} />
      <Card>
        {q.isLoading ? <Spinner /> : !q.data?.length ? <Empty>Aucune recherche</Empty> : (
          <div className="tw">
            <table>
              <thead><tr><th>Libellé</th><th>Statut</th><th>Avancement</th><th>Échecs</th><th>Bruts</th><th>Prospects</th><th>Créée</th><th>Terminée</th></tr></thead>
              <tbody>
                {q.data.map((j) => {
                  const pct = j.planned_tasks ? ((j.planned_tasks - j.pending_tasks) / j.planned_tasks) * 100 : 0;
                  return (
                    <tr key={j.id} className="click" onClick={() => nav(`/searches/${j.id}`)}>
                      <td>{j.label || <span className="muted">{j.id.slice(0, 8)}</span>}</td>
                      <td><Badge>{j.status}</Badge></td>
                      <td style={{ minWidth: 160 }}>
                        <Progress value={pct} />
                        <small className="muted">{j.planned_tasks - j.pending_tasks}/{j.planned_tasks}</small>
                      </td>
                      <td>{j.failed_tasks}</td>
                      <td>{fmtNum(j.raw_count)}</td>
                      <td>{fmtNum(j.prospect_count)}</td>
                      <td>{fmtDate(j.created_at)}</td>
                      <td>{fmtDate(j.finished_at)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}