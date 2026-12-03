import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, CheckCircle2, Eye, EyeOff, Plug, Save, Trash2 } from 'lucide-react';
import { ApiError, api, getCfg, setCfg } from '../api';
import { Badge, Btn, Card, ErrorBox, Field, PageHead, Spinner, useToast } from '../components/ui';

export default function Settings() {
  const [tab, setTab] = useState('ui');
  return (
    <div className="page">
      <PageHead title="Configuration" subtitle="Connexion à l’API et paramètres du backend (.env)" />
      <div className="tabs">
        <button className={`tab ${tab === 'ui' ? 'on' : ''}`} onClick={() => setTab('ui')}>Connexion & interface</button>
        <button className={`tab ${tab === 'env' ? 'on' : ''}`} onClick={() => setTab('env')}>Backend (.env)</button>
      </div>
      {tab === 'ui' ? <Connection /> : <EnvEditor />}
    </div>
  );
}

/* ----------------------------- Connexion locale ----------------------------- */
function Connection() {
  const toast = useToast();
  const qc = useQueryClient();
  const [cfg, setLocal] = useState(getCfg());
  const [show, setShow] = useState(false);
  const [res, setRes] = useState(null);

  const save = () => { setCfg(cfg); qc.invalidateQueries(); toast('Connexion enregistrée', 'success'); };
  const test = async () => {
    setCfg(cfg);
    setRes({ loading: true });
    try {
      await api.health();
      await api.stats();
      setRes({ ok: true, msg: 'API joignable et clé valide.' });
    } catch (e) {
      setRes({ ok: false, msg: e instanceof ApiError && e.status === 401 ? 'API joignable mais clé refusée (SECRET_KEY).' : e.message });
    }
  };

  return (
    <div className="grid g2">
      <Card title="Accès à l’API">
        <Field label="URL de l’API" hint="Laisser vide si le front est servi par le même nginx (proxy /v1) ou via le proxy Vite en dev.">
          <input value={cfg.baseUrl} onChange={(e) => setLocal({ ...cfg, baseUrl: e.target.value })} placeholder="http://localhost:8000" />
        </Field>
        <Field label="Clé API (SECRET_KEY du backend)" hint="Envoyée dans l’en-tête X-Api-Key. Stockée uniquement dans ce navigateur.">
          <div className="pw">
            <input type={show ? 'text' : 'password'} value={cfg.apiKey} onChange={(e) => setLocal({ ...cfg, apiKey: e.target.value })} />
            <button type="button" onClick={() => setShow(!show)}>{show ? <EyeOff size={16} /> : <Eye size={16} />}</button>
          </div>
        </Field>
        {res && !res.loading && (
          <div className={`alert ${res.ok ? 'ok' : 'err'}`}>{res.ok ? <CheckCircle2 size={16} /> : <AlertTriangle size={16} />}{res.msg}</div>
        )}
        <div className="row">
          <Btn variant="ghost" icon={Plug} loading={res?.loading} onClick={test}>Tester</Btn>
          <Btn icon={Save} onClick={save}>Enregistrer</Btn>
        </div>
      </Card>
      <Card title="Données locales">
        <p className="muted">Le brouillon de recherche et le thème sont stockés dans le navigateur.</p>
        <Btn variant="danger" icon={Trash2} onClick={() => { localStorage.removeItem('pd_draft'); toast('Brouillon supprimé', 'success'); }}>
          Supprimer le brouillon de recherche
        </Btn>
      </Card>
    </div>
  );
}

/* ----------------------------- Éditeur .env ----------------------------- */
function EnvEditor() {
  const toast = useToast();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ['config'], queryFn: api.config, retry: false });
  const [vals, setVals] = useState({});
  const [reveal, setReveal] = useState({});
  const [restart, setRestart] = useState(false);

  useEffect(() => { setVals({}); }, [q.data]);

  const save = useMutation({
    mutationFn: () => api.saveConfig(vals),
    onSuccess: (r) => {
      toast(`${r.saved.length} variable(s) enregistrée(s)`, 'success');
      setRestart(true);
      qc.invalidateQueries({ queryKey: ['config'] });
    },
    onError: (e) => toast(e.message, 'error'),
  });

  if (q.isLoading) return <Spinner />;
  if (q.error) {
    return (
      <Card>
        <div className="alert err"><AlertTriangle size={16} />
          <div>
            {q.error.status === 404
              ? 'L’endpoint /v1/config n’existe pas : appliquez le patch backend (section 1d).'
              : q.error.message}
          </div>
        </div>
      </Card>
    );
  }

  const groups = {};
  q.data.fields.forEach((f) => { (groups[f.group] ||= []).push(f); });
  const dirty = Object.keys(vals).length;
  const cur = (f) => (f.key in vals ? vals[f.key] : f.secret ? '' : f.value);

  return (
    <>
      {!q.data.exists && <div className="alert"><AlertTriangle size={16} />Fichier {q.data.env_file} introuvable : il sera créé à l’enregistrement.</div>}
      {restart && (
        <div className="alert ok">
          <CheckCircle2 size={16} />
          <div>
            Enregistré. Les services lisent le <code>.env</code> au démarrage, donc recréez-les :
            <br /><code>docker compose up -d --force-recreate api worker beat</code>
          </div>
        </div>
      )}
      <ErrorBox error={save.error} />
      <div className="grid g2">
        {Object.entries(groups).map(([g, fields]) => (
          <Card key={g} title={g}>
            {fields.map((f) => (
              <Field key={f.key} label={<span>{f.label} <small className="muted">{f.key}</small> {f.is_set ? <Badge tone="green">défini</Badge> : <Badge>vide</Badge>}</span>} hint={f.help}>
                <div className="pw">
                  <input
                    type={f.secret && !reveal[f.key] ? 'password' : f.type === 'number' ? 'number' : 'text'}
                    value={cur(f)}
                    placeholder={f.secret ? (f.is_set ? `${f.value} (inchangé)` : 'non défini') : ''}
                    autoComplete="off"
                    onChange={(e) => setVals({ ...vals, [f.key]: e.target.value })}
                  />
                  {f.secret && (
                    <button type="button" onClick={() => setReveal({ ...reveal, [f.key]: !reveal[f.key] })}>
                      {reveal[f.key] ? <EyeOff size={16} /> : <Eye size={16} />}
                    </button>
                  )}
                </div>
                {f.secret && f.is_set && (
                  <small>
                    <a href="#" onClick={(e) => { e.preventDefault(); setVals({ ...vals, [f.key]: '' }); }}>Effacer cette valeur</a>
                  </small>
                )}
              </Field>
            ))}
          </Card>
        ))}
      </div>
      <div className="row mt" style={{ justifyContent: 'flex-end', position: 'sticky', bottom: 16 }}>
        <span className="muted" style={{ flex: 'none' }}>{dirty ? `${dirty} modification(s) non enregistrée(s)` : 'Aucune modification'}</span>
        <Btn variant="ghost" disabled={!dirty} onClick={() => setVals({})} style={{ flex: 'none' }}>Annuler</Btn>
        <Btn icon={Save} disabled={!dirty} loading={save.isPending} onClick={() => save.mutate()} style={{ flex: 'none' }}>Enregistrer dans .env</Btn>
      </div>
    </>
  );
}