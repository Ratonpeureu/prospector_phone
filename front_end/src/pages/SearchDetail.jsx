import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate, useParams } from 'react-router-dom';
import { Ban, CheckCheck, FileDown, Globe, Layers, Users } from 'lucide-react';
import { api } from '../api';
import { Badge, Btn, Card, Drawer, ErrorBox, Field, PageHead, Progress, Spinner, Stat, Chips, fmtDate, fmtNum, useToast } from '../components/ui';

const LINES = ['mobile', 'fixed', 'voip', 'tollfree'];

export default function SearchDetail() {
  const { id } = useParams();
  const qc = useQueryClient();
  const nav = useNavigate();
  const toast = useToast();
  const [exp, setExp] = useState(false);
  const [f, setF] = useState({ min_score: 0, dnc_policy: 'any', validation_floor: 'any', line_types: [], min_confidence: 0, max_prospects: 5000 });

  const q = useQuery({
    queryKey: ['search', id], queryFn: () => api.search(id),
    refetchInterval: (query) => (['running', 'queued'].includes(query.state.data?.status) ? 2500 : false),
  });
  const j = q.data;
  const pct = j?.planned_tasks ? ((j.planned_tasks - j.pending_tasks) / j.planned_tasks) * 100 : 0;
  const live = ['running', 'queued'].includes(j?.status);

  const act = (fn, msg) => useMutation({
    mutationFn: () => fn(id),
    onSuccess: () => { toast(msg, 'success'); qc.invalidateQueries({ queryKey: ['search', id] }); },
    onError: (e) => toast(e.message, 'error'),
  });
  const cancel = act(api.cancel, 'Recherche annulée');
  const validate = act(api.validateJob, 'Validation mise en file');
  const cascade = act(api.cascade, 'Crawl des sites mis en file');

  const makeExport = useMutation({
    mutationFn: () => api.createExport({ job_id: id, criteria: { ...j.criteria, ...f, min_score: Number(f.min_score), min_confidence: Number(f.min_confidence), max_prospects: Number(f.max_prospects) } }),
    onSuccess: () => { toast('Export en cours de génération', 'success'); nav('/exports'); },
    onError: (e) => toast(e.message, 'error'),
  });

  if (q.isLoading) return <div className="page"><Spinner /></div>;
  if (q.error) return <div className="page"><ErrorBox error={q.error} /></div>;

  return (
    <div className="page">
      <PageHead
        title={j.label || `Recherche ${id.slice(0, 8)}`}
        subtitle={`Créée le ${fmtDate(j.created_at)} · terminée le ${fmtDate(j.finished_at)}`}
        actions={<>
          {live && <Btn variant="danger" icon={Ban} loading={cancel.isPending} onClick={() => cancel.mutate()}>Annuler</Btn>}
          <Btn variant="ghost" icon={Globe} loading={cascade.isPending} onClick={() => cascade.mutate()}>Crawler les sites</Btn>
          <Btn variant="ghost" icon={CheckCheck} loading={validate.isPending} onClick={() => validate.mutate()}>Valider</Btn>
          <Btn icon={FileDown} onClick={() => setExp(true)}>Exporter</Btn>
        </>}
      />
      <div className="grid g4">
        <Stat icon={Layers} label="Tâches planifiées" value={fmtNum(j.planned_tasks)} />
        <Stat icon={Layers} label="Tâches restantes" value={fmtNum(j.pending_tasks)} />
        <Stat icon={Users} label="Prospects" value={fmtNum(j.prospect_count)} />
        <Stat icon={Layers} label="Annonces brutes" value={fmtNum(j.raw_count)} />
      </div>
      <Card title="Avancement" className="mt" actions={<Badge>{j.status}</Badge>}>
        <Progress value={pct} />
        <p className="muted">{Math.round(pct)} % · {j.failed_tasks} tâche(s) en échec{live ? ' · actualisation automatique' : ''}</p>
        {j.error && <div className="alert err">{j.error}</div>}
        {j.unsupported?.length > 0 && (
          <p className="muted">Champs filtrés a posteriori : {j.unsupported.map((u) => <Badge key={u} tone="amber">{u}</Badge>)}</p>
        )}
      </Card>
      <Card title="Critères" className="mt">
        <pre style={{ margin: 0, overflow: 'auto', fontSize: 12.5, maxHeight: 320 }}>{JSON.stringify(j.criteria, null, 2)}</pre>
      </Card>

      <Drawer open={exp} onClose={() => setExp(false)} title="Exporter en CSV">
        <p className="muted">Les critères de la recherche sont repris ; affinez les filtres de sortie.</p>
        <Field label={`Score minimum : ${f.min_score}`}><input type="range" min={0} max={100} value={f.min_score} onChange={(e) => setF({ ...f, min_score: e.target.value })} /></Field>
        <Field label={`Confiance minimum : ${f.min_confidence}`}><input type="range" min={0} max={1} step={0.05} value={f.min_confidence} onChange={(e) => setF({ ...f, min_confidence: e.target.value })} /></Field>
        <Field label="DNC">
          <select value={f.dnc_policy} onChange={(e) => setF({ ...f, dnc_policy: e.target.value })}>
            <option value="any">Aucune restriction</option><option value="exclude_listed">Exclure les inscrits</option><option value="clear_only">Non inscrits vérifiés</option>
          </select>
        </Field>
        <Field label="Validation minimale">
          <select value={f.validation_floor} onChange={(e) => setF({ ...f, validation_floor: e.target.value })}>
            <option value="any">Aucune</option><option value="format">Format validé</option><option value="lookup">Lookup HLR</option>
          </select>
        </Field>
        <Field label="Types de ligne"><Chips options={LINES} value={f.line_types} onChange={(v) => setF({ ...f, line_types: v })} /></Field>
        <Field label="Nombre max de lignes"><input type="number" value={f.max_prospects} onChange={(e) => setF({ ...f, max_prospects: e.target.value })} /></Field>
        <Btn icon={FileDown} loading={makeExport.isPending} onClick={() => makeExport.mutate()}>Générer l’export</Btn>
      </Drawer>
    </div>
  );
}