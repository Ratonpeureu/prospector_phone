import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Copy, Download, ShieldCheck, Wand2 } from 'lucide-react';
import { api } from '../api';
import { Badge, Btn, Card, Empty, ErrorBox, PageHead, useToast } from '../components/ui';

export default function Phones() {
  const toast = useToast();
  const [txt, setTxt] = useState('');
  const list = () => txt.split('\n').map((s) => s.trim()).filter(Boolean);

  const norm = useMutation({ mutationFn: () => api.normalize(list()), onError: (e) => toast(e.message, 'error') });
  const val = useMutation({
    mutationFn: () => api.validatePhones(list()),
    onSuccess: (r) => toast(`${r.queued} numéro(s) mis en file de validation`, 'success'),
    onError: (e) => toast(e.message, 'error'),
  });
  const r = norm.data;

  const csv = () => {
    const lines = ['brut;e164;type;operateur', ...r.valid.map((v) => `${v.raw};${v.e164};${v.type};${v.carrier || ''}`)];
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob(['\ufeff' + lines.join('\n')], { type: 'text/csv' }));
    a.download = 'numeros.csv'; a.click();
  };

  return (
    <div className="page">
      <PageHead title="Outils téléphone" subtitle="Normalisation E.164, type de ligne, opérateur et mise en validation (2000 max / 5000 pour la validation)" />
      <div className="grid g2">
        <Card title="Numéros à traiter">
          <textarea value={txt} onChange={(e) => setTxt(e.target.value)} placeholder={'01 44 55 66 77\n+33 6 12 34 56 78\n06.12.34.56.78 poste 12'} style={{ minHeight: 260 }} />
          <div className="row mt wrap">
            <Btn icon={Wand2} loading={norm.isPending} disabled={!txt.trim()} onClick={() => norm.mutate()}>Normaliser</Btn>
            <Btn variant="ghost" icon={ShieldCheck} loading={val.isPending} disabled={!txt.trim()} onClick={() => val.mutate()}>Valider (DNC, opérateur)</Btn>
          </div>
          <ErrorBox error={norm.error} />
        </Card>
        <Card
          title="Résultat"
          actions={r?.valid?.length > 0 && <>
            <Btn variant="ghost" className="sm" icon={Copy} onClick={() => { navigator.clipboard.writeText(r.valid.map((v) => v.e164).join('\n')); toast('E.164 copiés', 'success'); }}>Copier</Btn>
            <Btn variant="ghost" className="sm" icon={Download} onClick={csv}>CSV</Btn>
          </>}
        >
          {!r ? <Empty>Lancez une normalisation</Empty> : (
            <div className="tw" style={{ maxHeight: 420 }}>
              <p><Badge tone="green">{r.valid.length} valides</Badge> <Badge tone="red">{r.invalid.length} invalides</Badge></p>
              <table>
                <thead><tr><th>Brut</th><th>E.164</th><th>Type</th><th>Opérateur</th></tr></thead>
                <tbody>
                  {r.valid.map((v, i) => <tr key={i}><td>{v.raw}</td><td>{v.e164}</td><td><Badge>{v.type}</Badge></td><td>{v.carrier || '—'}</td></tr>)}
                  {r.invalid.map((v, i) => <tr key={`i${i}`}><td>{v.raw}</td><td colSpan={3} className="muted">{v.error}</td></tr>)}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}