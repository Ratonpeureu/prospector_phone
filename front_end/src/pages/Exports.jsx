import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Download } from 'lucide-react';
import { api } from '../api';
import { Badge, Btn, Card, Empty, ErrorBox, PageHead, Spinner, fmtDate, fmtNum, useToast } from '../components/ui';

export default function Exports() {
  const toast = useToast();
  const [busy, setBusy] = useState(null);
  const q = useQuery({
    queryKey: ['exports'], queryFn: api.exports,
    refetchInterval: (query) => ((query.state.data || []).some((e) => ['queued', 'running'].includes(e.status)) ? 2500 : false),
  });
  const dl = async (id) => {
    setBusy(id);
    try { await api.downloadExport(id); } catch (e) { toast(e.message, 'error'); } finally { setBusy(null); }
  };
  return (
    <div className="page">
      <PageHead title="Exports" subtitle="Fichiers CSV générés (séparateur « ; », UTF-8 avec BOM, compatible Excel)" />
      <Card>
        <ErrorBox error={q.error} />
        {q.isLoading ? <Spinner /> : !q.data?.length ? <Empty>Aucun export — lancez-en un depuis le détail d’une recherche</Empty> : (
          <table>
            <thead><tr><th>ID</th><th>Statut</th><th>Lignes</th><th>Créé</th><th>Terminé</th><th /></tr></thead>
            <tbody>
              {q.data.map((e) => (
                <tr key={e.id}>
                  <td>{e.id.slice(0, 8)}</td><td><Badge>{e.status}</Badge></td><td>{fmtNum(e.row_count)}</td>
                  <td>{fmtDate(e.created_at)}</td><td>{fmtDate(e.finished_at)}</td>
                  <td style={{ textAlign: 'right' }}>
                    <Btn className="sm" icon={Download} disabled={e.status !== 'done'} loading={busy === e.id} onClick={() => dl(e.id)}>Télécharger</Btn>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}