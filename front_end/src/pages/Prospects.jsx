import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ChevronLeft, ChevronRight, Globe, MapPin, PhoneCall, Search as SearchIcon, ShieldOff, Sparkles } from 'lucide-react';
import { api } from '../api';
import { Badge, Btn, Card, Drawer, Empty, ErrorBox, PageHead, Progress, Spinner, Toggle, fmtDate, fmtNum, useToast } from '../components/ui';

function useDebounced(v, ms = 350) {
  const [d, setD] = useState(v);
  useEffect(() => { const t = setTimeout(() => setD(v), ms); return () => clearTimeout(t); }, [v, ms]);
  return d;
}

export default function Prospects() {
  const [flt, setFlt] = useState({ q: '', region: '', dept: '', naf: '', min_score: 0, exclude_dnc: false });
  const [page, setPage] = useState(1);
  const [sel, setSel] = useState(null);
  const size = 50;
  const dflt = useDebounced(flt);

  useEffect(() => setPage(1), [dflt]);
  const q = useQuery({
    queryKey: ['prospects', dflt, page],
    queryFn: () => api.prospects({ ...dflt, exclude_dnc: dflt.exclude_dnc || '', min_score: dflt.min_score || '', page, size }),
    placeholderData: (prev) => prev,
  });
  const pages = Math.max(1, Math.ceil((q.data?.total || 0) / size));
  const set = (k, v) => setFlt((f) => ({ ...f, [k]: v }));

  return (
    <div className="page">
      <PageHead title="Prospects" subtitle={`${fmtNum(q.data?.total)} résultat(s)`} />
      <Card>
        <div className="grid g4">
          <div className="field"><label>Nom</label>
            <div style={{ position: 'relative' }}><SearchIcon size={14} style={{ position: 'absolute', left: 10, top: 11, color: 'var(--muted)' }} />
              <input style={{ paddingLeft: 30 }} value={flt.q} onChange={(e) => set('q', e.target.value)} placeholder="Rechercher…" /></div>
          </div>
          <div className="field"><label>Région</label><input value={flt.region} onChange={(e) => set('region', e.target.value)} /></div>
          <div className="field"><label>Département</label><input value={flt.dept} onChange={(e) => set('dept', e.target.value)} /></div>
          <div className="field"><label>Code NAF</label><input value={flt.naf} onChange={(e) => set('naf', e.target.value)} placeholder="62.01Z" /></div>
        </div>
        <div className="row wrap">
          <div className="field" style={{ maxWidth: 300 }}><label>Score min : {flt.min_score}</label>
            <input type="range" min={0} max={100} value={flt.min_score} onChange={(e) => set('min_score', e.target.value)} /></div>
          <Toggle label="Exclure inscrits DNC" checked={flt.exclude_dnc} onChange={(v) => set('exclude_dnc', v)} />
        </div>
      </Card>

      <Card className="mt">
        <ErrorBox error={q.error} />
        {q.isLoading ? <Spinner /> : !q.data?.items?.length ? <Empty>Aucun prospect</Empty> : (
          <div className="tw">
            <table>
              <thead><tr><th>Entreprise</th><th>NAF</th><th>Ville</th><th>Téléphones</th><th>Score</th><th>DNC</th><th>Src</th></tr></thead>
              <tbody>
                {q.data.items.map((p) => (
                  <tr key={p.id} className="click" onClick={() => setSel(p.id)}>
                    <td><b>{p.display_name || '—'}</b><br /><small className="muted">{p.siret}</small></td>
                    <td>{p.naf_code}</td>
                    <td>{p.postal_code} {p.city}</td>
                    <td>{(p.phones || []).slice(0, 2).map((ph) => <div key={ph.e164}>{ph.e164} <Badge>{ph.type}</Badge></div>)}
                      {(p.phones || []).length > 2 && <small className="muted">+{p.phones.length - 2}</small>}</td>
                    <td style={{ minWidth: 100 }}>{Math.round(p.score)}<Progress value={p.score} /></td>
                    <td><Badge>{p.dnc}</Badge></td>
                    <td>{p.source_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="row mt" style={{ justifyContent: 'flex-end' }}>
          <span className="muted" style={{ flex: 'none' }}>Page {page} / {pages}</span>
          <Btn variant="ghost" className="sm" disabled={page <= 1} onClick={() => setPage(page - 1)} style={{ flex: 'none' }}><ChevronLeft size={14} /></Btn>
          <Btn variant="ghost" className="sm" disabled={page >= pages} onClick={() => setPage(page + 1)} style={{ flex: 'none' }}><ChevronRight size={14} /></Btn>
        </div>
      </Card>
      <ProspectDrawer id={sel} onClose={() => setSel(null)} />
    </div>
  );
}

function ProspectDrawer({ id, onClose }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [outcome, setOutcome] = useState('no_answer');
  const q = useQuery({ queryKey: ['prospect', id], queryFn: () => api.prospect(id), enabled: !!id });
  const p = q.data;
  const refresh = () => { qc.invalidateQueries({ queryKey: ['prospect', id] }); qc.invalidateQueries({ queryKey: ['prospects'] }); };
  const run = (fn, msg) => ({ onSuccess: () => { toast(msg, 'success'); refresh(); }, onError: (e) => toast(e.message, 'error'), mutationFn: fn });
  const enrich = useMutation(run(() => api.enrich(id), 'Enrichissement en file'));
  const ban = useMutation(run(() => api.ban(id), 'Vérification BAN en file'));
  const sup = useMutation(run((e164) => api.suppress(e164), 'Numéro supprimé / opposé'));
  const call = useMutation(run((e164) => api.logCall(e164, outcome), 'Appel enregistré'));

  const rows = p ? [
    ['Raison sociale', p.legal_name], ['SIRET', p.siret], ['SIREN', p.siren], ['NAF', p.naf_code],
    ['Forme juridique', p.legal_form], ['Effectif', p.employee_count], ['Adresse', [p.street, p.postal_code, p.city].filter(Boolean).join(', ')],
    ['Site web', p.website], ['Adresse BAN', p.ban_valid == null ? '—' : p.ban_valid ? 'valide' : 'non valide'],
    ['Sources', p.source_count], ['Vu pour la dernière fois', fmtDate(p.last_seen_at)],
  ] : [];

  return (
    <Drawer open={!!id} onClose={onClose} title={p?.display_name || 'Prospect'}>
      {q.isLoading ? <Spinner /> : p && (
        <>
          <div className="row wrap" style={{ marginBottom: 14 }}>
            <Badge>{p.dnc}</Badge>{p.is_suppressed && <Badge tone="red">supprimé</Badge>}
            <b style={{ flex: 'none' }}>Score {Math.round(p.score)}</b><span />
          </div>
          <dl className="kv">{rows.map(([k, v]) => <><dt key={k}>{k}</dt><dd>{v ?? '—'}</dd></>)}</dl>
          <div className="row wrap mt" style={{ justifyContent: 'flex-start' }}>
            <Btn variant="ghost" className="sm" icon={Sparkles} loading={enrich.isPending} onClick={() => enrich.mutate()} style={{ flex: 'none' }}>Enrichir</Btn>
            <Btn variant="ghost" className="sm" icon={MapPin} loading={ban.isPending} onClick={() => ban.mutate()} style={{ flex: 'none' }}>Vérifier l’adresse</Btn>
            {p.website && <a href={p.website.startsWith('http') ? p.website : `https://${p.website}`} target="_blank" rel="noreferrer"><Btn variant="ghost" className="sm" icon={Globe}>Site</Btn></a>}
          </div>
          <h2 className="mt">Téléphones</h2>
          <div className="field mt"><label>Résultat d’appel à enregistrer</label>
            <select value={outcome} onChange={(e) => setOutcome(e.target.value)}>
              <option value="no_answer">Pas de réponse</option><option value="answered">Répondu</option>
              <option value="interested">Intéressé</option><option value="not_interested">Pas intéressé</option>
              <option value="wrong_number">Mauvais numéro</option><option value="callback">À rappeler</option>
            </select></div>
          {(p.phones || []).map((ph) => (
            <Card key={ph.e164} className="mt">
              <div className="row wrap">
                <b style={{ flex: 'none' }}>{ph.e164}</b>
                <Badge>{ph.type}</Badge><Badge>{ph.validation}</Badge>
                {ph.is_primary && <Badge tone="blue">principal</Badge>}
              </div>
              <p className="muted" style={{ margin: '6px 0' }}>{ph.carrier || 'Opérateur inconnu'} · confiance {Number(ph.confidence).toFixed(2)}</p>
              <div className="row" style={{ justifyContent: 'flex-start' }}>
                <Btn className="sm" icon={PhoneCall} loading={call.isPending} onClick={() => call.mutate(ph.e164)} style={{ flex: 'none' }}>Logguer appel</Btn>
                <Btn variant="danger" className="sm" icon={ShieldOff} onClick={() => confirm(`Supprimer ${ph.e164} ?`) && sup.mutate(ph.e164)} style={{ flex: 'none' }}>Opposition</Btn>
              </div>
            </Card>
          ))}
        </>
      )}
    </Drawer>
  );
}