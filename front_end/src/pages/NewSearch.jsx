import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { AlertTriangle, Eye, RotateCcw, Rocket } from 'lucide-react';
import { api } from '../api';
import { Btn, Card, Chips, ErrorBox, Field, PageHead, TagInput, Toggle, useToast } from '../components/ui';

const LEGAL = ['ei', 'micro', 'sarl', 'eurl', 'sas', 'sasu', 'sa', 'sci', 'scp', 'snc', 'asso'];
const LINES = ['mobile', 'fixed', 'voip', 'tollfree'];
const STATUSES = ['stable', 'experimental', 'disabled'];

const DEFAULT = {
  label: '', idempotency_key: '',
  countries: ['FR'], region_codes: [], dept_codes: [], insee_codes: [], cities: [],
  postal_codes: [], postal_prefixes: [], center_lat: '', center_lon: '', radius_m: 20000,
  keywords: [], naf_codes: [], naf_sections: [], legal_forms: [],
  employee_min: '', employee_max: '', created_after: '', created_before: '',
  domains: [], vat_numbers: [],
  dial_codes: ['+33'], line_types: [], carriers_include: [], carriers_exclude: [],
  prefix_include: [], prefix_exclude: [], exclude_premium: true, exclude_tollfree: false,
  require_website: false, require_siret: false, dnc_policy: 'any', validation_floor: 'any',
  min_score: 0, min_sources: 1, min_confidence: 0,
  exclude_called_since_days: '', exclude_list_ids: [],
  include_sources: [], exclude_sources: [], include_statuses: ['stable', 'experimental'],
  max_prospects: 5000, max_tasks: 600, per_source_max_pages: 3,
};

const NUM_NULLABLE = ['center_lat', 'center_lon', 'employee_min', 'employee_max', 'exclude_called_since_days'];
const NUM = ['radius_m', 'min_score', 'min_sources', 'min_confidence', 'max_prospects', 'max_tasks', 'per_source_max_pages'];

function toPayload(f, withMeta) {
  const p = {};
  for (const [k, v] of Object.entries(f)) {
    if (k === 'label' || k === 'idempotency_key') { if (withMeta && v) p[k] = v; continue; }
    if (NUM_NULLABLE.includes(k)) p[k] = v === '' ? null : Number(v);
    else if (NUM.includes(k)) p[k] = Number(v);
    else if (k === 'created_after' || k === 'created_before') p[k] = v || null;
    else p[k] = v;
  }
  return p;
}

export default function NewSearch() {
  const nav = useNavigate();
  const toast = useToast();
  const [form, setForm] = useState(() => {
    try { return { ...DEFAULT, ...JSON.parse(localStorage.getItem('pd_draft') || '{}') }; } catch { return DEFAULT; }
  });
  const [preview, setPreview] = useState(null);
  const sources = useQuery({ queryKey: ['sources'], queryFn: api.sources });

  useEffect(() => { localStorage.setItem('pd_draft', JSON.stringify(form)); }, [form]);
  const set = (k, v) => { setForm((f) => ({ ...f, [k]: v })); setPreview(null); };

  const errors = useMemo(() => {
    const f = form, e = [];
    if (!(f.keywords.length || f.naf_codes.length || f.naf_sections.length || f.domains.length || f.vat_numbers.length))
      e.push('Ajoutez au moins un mot-clé, un code NAF, un domaine ou une TVA.');
    if (!(f.region_codes.length || f.dept_codes.length || f.insee_codes.length || f.cities.length ||
          f.postal_codes.length || f.postal_prefixes.length || f.center_lat !== '' || f.domains.length || f.vat_numbers.length))
      e.push('Ajoutez un critère géographique (ou un domaine / une TVA).');
    if ((f.center_lat === '') !== (f.center_lon === '')) e.push('Latitude et longitude vont ensemble.');
    if (f.employee_min !== '' && f.employee_max !== '' && +f.employee_min > +f.employee_max) e.push('Effectif min > effectif max.');
    [...f.prefix_include, ...f.prefix_exclude].forEach((p) => {
      if (!/^\d+$/.test(p) || ![2, 4, 6].includes(p.length)) e.push(`Préfixe invalide : ${p} (2, 4 ou 6 chiffres)`);
    });
    return e;
  }, [form]);

  const prev = useMutation({ mutationFn: () => api.preview(toPayload(form)), onSuccess: setPreview, onError: (e) => toast(e.message, 'error') });
  const launch = useMutation({
    mutationFn: () => api.createSearch(toPayload(form, true)),
    onSuccess: (r) => { toast('Recherche lancée', 'success'); nav(`/searches/${r.job_id}`); },
    onError: (e) => toast(e.message, 'error'),
  });

  const L = (k, label, props = {}) => <Field label={label} hint={props.hint}><TagInput value={form[k]} onChange={(v) => set(k, v)} placeholder={props.ph} validate={props.validate} /></Field>;
  const N = (k, label, props = {}) => <Field label={label} hint={props.hint}><input type="number" value={form[k]} onChange={(e) => set(k, e.target.value)} {...props.input} /></Field>;
  const srcSlugs = (sources.data || []).map((s) => s.slug);

  return (
    <div className="page">
      <PageHead
        title="Nouvelle recherche"
        subtitle="Définissez vos critères — le brouillon est sauvegardé automatiquement"
        actions={<Btn variant="ghost" icon={RotateCcw} onClick={() => { setForm(DEFAULT); setPreview(null); }}>Réinitialiser</Btn>}
      />
      <div className="split">
        <div className="grid">
          <Card title="1. Cible">
            <div className="grid g2">
              {L('keywords', 'Mots-clés', { ph: 'plombier, boulangerie…' })}
              {L('naf_codes', 'Codes NAF', { ph: '62.01Z' })}
              {L('naf_sections', 'Sections NAF', { ph: 'A, C, F…' })}
              <Field label="Formes juridiques"><Chips options={LEGAL} value={form.legal_forms} onChange={(v) => set('legal_forms', v)} /></Field>
              {N('employee_min', 'Effectif min')}
              {N('employee_max', 'Effectif max')}
              <Field label="Créée après"><input type="date" value={form.created_after} onChange={(e) => set('created_after', e.target.value)} /></Field>
              <Field label="Créée avant"><input type="date" value={form.created_before} onChange={(e) => set('created_before', e.target.value)} /></Field>
            </div>
          </Card>

          <Card title="2. Zone géographique">
            <div className="grid g2">
              {L('countries', 'Pays', { ph: 'FR' })}
              {L('region_codes', 'Régions', { ph: '11, 93…' })}
              {L('dept_codes', 'Départements', { ph: '75, 13…' })}
              {L('cities', 'Villes', { ph: 'Lyon' })}
              {L('postal_codes', 'Codes postaux', { ph: '75011' })}
              {L('postal_prefixes', 'Préfixes postaux', { ph: '75, 920' })}
              {L('insee_codes', 'Codes INSEE', { ph: '75111' })}
              <div />
              {N('center_lat', 'Latitude centre', { input: { step: 'any' } })}
              {N('center_lon', 'Longitude centre', { input: { step: 'any' } })}
              {N('radius_m', 'Rayon (m)', { input: { min: 200, max: 100000 } })}
            </div>
          </Card>

          <Card title="3. Domaines & TVA (optionnel)">
            <div className="grid g2">
              {L('domains', 'Domaines à crawler', { ph: 'exemple.fr', hint: 'Max 2000 — 400 traités par job' })}
              {L('vat_numbers', 'Numéros de TVA', { ph: 'FR12345678901' })}
            </div>
          </Card>

          <Card title="4. Téléphones">
            <div className="grid g2">
              {L('dial_codes', 'Indicatifs', { ph: '+33' })}
              <Field label="Types de ligne"><Chips options={LINES} value={form.line_types} onChange={(v) => set('line_types', v)} /></Field>
              {L('carriers_include', 'Opérateurs inclus', { ph: 'Orange' })}
              {L('carriers_exclude', 'Opérateurs exclus', { ph: 'Free' })}
              {L('prefix_include', 'Préfixes inclus', { ph: '06, 0612', validate: (p) => /^\d+$/.test(p) && [2, 4, 6].includes(p.length) })}
              {L('prefix_exclude', 'Préfixes exclus', { ph: '0899', validate: (p) => /^\d+$/.test(p) && [2, 4, 6].includes(p.length) })}
            </div>
            <Toggle label="Exclure les numéros surtaxés" checked={form.exclude_premium} onChange={(v) => set('exclude_premium', v)} />
            <Toggle label="Exclure les numéros verts" checked={form.exclude_tollfree} onChange={(v) => set('exclude_tollfree', v)} />
          </Card>

          <Card title="5. Qualité & conformité">
            <div className="grid g2">
              <Field label="Politique liste d’opposition (DNC)">
                <select value={form.dnc_policy} onChange={(e) => set('dnc_policy', e.target.value)}>
                  <option value="any">Aucune restriction</option>
                  <option value="exclude_listed">Exclure les inscrits</option>
                  <option value="clear_only">Uniquement vérifiés non inscrits</option>
                </select>
              </Field>
              <Field label="Validation minimale">
                <select value={form.validation_floor} onChange={(e) => set('validation_floor', e.target.value)}>
                  <option value="any">Aucune</option>
                  <option value="format">Format validé</option>
                  <option value="lookup">Lookup opérateur (HLR)</option>
                </select>
              </Field>
              <Field label={`Score minimum : ${form.min_score}`}>
                <input type="range" min={0} max={100} value={form.min_score} onChange={(e) => set('min_score', e.target.value)} />
              </Field>
              <Field label={`Confiance minimum : ${form.min_confidence}`}>
                <input type="range" min={0} max={1} step={0.05} value={form.min_confidence} onChange={(e) => set('min_confidence', e.target.value)} />
              </Field>
              {N('min_sources', 'Sources minimum', { input: { min: 1, max: 50 } })}
              {N('exclude_called_since_days', 'Exclure appelés depuis (jours)')}
            </div>
            {L('exclude_list_ids', 'Exclure les listes (UUID)', { ph: 'uuid de liste' })}
            <Toggle label="Site web obligatoire" checked={form.require_website} onChange={(v) => set('require_website', v)} />
            <Toggle label="SIRET obligatoire" checked={form.require_siret} onChange={(v) => set('require_siret', v)} />
          </Card>

          <Card title="6. Sources & limites">
            <Field label="Statuts de sources autorisés"><Chips options={STATUSES} value={form.include_statuses} onChange={(v) => set('include_statuses', v)} /></Field>
            <Field label="Sources incluses (vide = toutes)"><Chips options={srcSlugs} value={form.include_sources} onChange={(v) => set('include_sources', v)} /></Field>
            <Field label="Sources exclues"><Chips options={srcSlugs} value={form.exclude_sources} onChange={(v) => set('exclude_sources', v)} /></Field>
            <div className="grid g3">
              {N('max_prospects', 'Prospects max', { input: { min: 1 } })}
              {N('max_tasks', 'Tâches max', { input: { min: 1, max: 50000 } })}
              {N('per_source_max_pages', 'Pages max / source', { input: { min: 1, max: 20 } })}
            </div>
          </Card>
        </div>

        <div className="sticky grid">
          <Card title="Lancement">
            <Field label="Libellé"><input value={form.label} onChange={(e) => set('label', e.target.value)} placeholder="Plombiers Bouches-du-Rhône" /></Field>
            <Field label="Clé d’idempotence" hint="Évite de relancer deux fois le même job"><input value={form.idempotency_key} onChange={(e) => set('idempotency_key', e.target.value)} /></Field>
            {errors.length > 0 && (
              <div className="alert"><AlertTriangle size={16} /><ul>{errors.map((e) => <li key={e}>{e}</li>)}</ul></div>
            )}
            <ErrorBox error={launch.error} />
            <div className="row">
              <Btn variant="ghost" icon={Eye} loading={prev.isPending} disabled={errors.length > 0} onClick={() => prev.mutate()}>Aperçu</Btn>
              <Btn icon={Rocket} loading={launch.isPending} disabled={errors.length > 0} onClick={() => launch.mutate()}>Lancer</Btn>
            </div>
          </Card>
          {preview && (
            <Card title={`Plan : ${preview.total_tasks} tâches`}>
              <table>
                <thead><tr><th>Source</th><th>Tâches</th></tr></thead>
                <tbody>{preview.sources.map((s) => <tr key={s.slug}><td>{s.slug}</td><td>{s.tasks}</td></tr>)}</tbody>
              </table>
              {preview.post_filtered_fields.length > 0 && (
                <p className="muted" style={{ fontSize: 12.5 }}>
                  Filtrés après coup (non supportés par certaines sources) : {preview.post_filtered_fields.join(', ')}
                </p>
              )}
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}