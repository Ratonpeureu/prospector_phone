import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { Activity, Database, Phone, Users } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { api } from '../api';
import { Badge, Btn, Card, Empty, ErrorBox, PageHead, Progress, Stat, fmtDate, fmtNum } from '../components/ui';

export default function Dashboard() {
  const stats = useQuery({ queryKey: ['stats'], queryFn: api.stats, refetchInterval: 10000 });
  const jobs = useQuery({ queryKey: ['searches'], queryFn: api.searches, refetchInterval: 5000 });

  const val = Object.entries(stats.data?.by_validation || {}).map(([name, value]) => ({ name, value }));
  const usage = stats.data?.usage_today || [];
  const list = jobs.data || [];
  const running = list.filter((j) => ['running', 'queued'].includes(j.status)).length;

  return (
    <div className="page">
      <PageHead
        title="Tableau de bord"
        subtitle="Vue d’ensemble de la base et des recherches en cours"
        actions={<Link to="/new"><Btn>Nouvelle recherche</Btn></Link>}
      />
      <ErrorBox error={stats.error} />
      <div className="grid g4">
        <Stat icon={Users} label="Prospects" value={fmtNum(stats.data?.prospects)} />
        <Stat icon={Phone} label="Numéros" value={fmtNum(stats.data?.phones)} />
        <Stat icon={Activity} label="Recherches actives" value={running} />
        <Stat icon={Database} label="Appels API aujourd’hui" value={fmtNum(usage.reduce((a, u) => a + u.calls, 0))} />
      </div>

      <div className="grid g2 mt">
        <Card title="Statut de validation des numéros">
          {val.length ? (
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={val}>
                <CartesianGrid strokeDasharray="3 3" stroke="#2a3348" />
                <XAxis dataKey="name" stroke="#8b95ab" fontSize={12} />
                <YAxis stroke="#8b95ab" fontSize={12} />
                <Tooltip contentStyle={{ background: '#121722', border: '1px solid #232b3d', borderRadius: 8 }} />
                <Bar dataKey="value" fill="#6366f1" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          ) : <Empty>Aucune donnée</Empty>}
        </Card>
        <Card title="Consommation des sources (aujourd’hui)">
          {usage.length ? (
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={usage}>
                <CartesianGrid strokeDasharray="3 3" stroke="#2a3348" />
                <XAxis dataKey="slug" stroke="#8b95ab" fontSize={11} />
                <YAxis stroke="#8b95ab" fontSize={12} />
                <Tooltip contentStyle={{ background: '#121722', border: '1px solid #232b3d', borderRadius: 8 }} />
                <Bar dataKey="calls" name="Appels" fill="#38bdf8" radius={[6, 6, 0, 0]} />
                <Bar dataKey="errors" name="Erreurs" fill="#ef4444" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          ) : <Empty>Aucun appel aujourd’hui</Empty>}
        </Card>
      </div>

      <Card title="Dernières recherches" className="mt" actions={<Link to="/searches">Tout voir</Link>}>
        {list.length ? (
          <div className="tw">
            <table>
              <thead><tr><th>Libellé</th><th>Statut</th><th>Avancement</th><th>Prospects</th><th>Créée</th></tr></thead>
              <tbody>
                {list.slice(0, 6).map((j) => {
                  const pct = j.planned_tasks ? ((j.planned_tasks - j.pending_tasks) / j.planned_tasks) * 100 : 0;
                  return (
                    <tr key={j.id} className="click" onClick={() => (location.href = `/searches/${j.id}`)}>
                      <td>{j.label || j.id.slice(0, 8)}</td>
                      <td><Badge>{j.status}</Badge></td>
                      <td style={{ width: 200 }}><Progress value={pct} /></td>
                      <td>{fmtNum(j.prospect_count)}</td>
                      <td>{fmtDate(j.created_at)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : <Empty>Aucune recherche pour l’instant</Empty>}
      </Card>
    </div>
  );
}