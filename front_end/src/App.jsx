import { useEffect, useState } from 'react';
import { NavLink, Navigate, Route, Routes } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Database, Download, LayoutDashboard, Moon, Phone, PhoneCall, PlusCircle, Search, Settings as Cog, Sun, Users } from 'lucide-react';
import { api } from './api';
import Dashboard from './pages/Dashboard';
import NewSearch from './pages/NewSearch';
import Searches from './pages/Searches';
import SearchDetail from './pages/SearchDetail';
import Prospects from './pages/Prospects';
import Sources from './pages/Sources';
import Exports from './pages/Exports';
import Phones from './pages/Phones';
import Settings from './pages/Settings';

const NAV = [
  ['/', 'Tableau de bord', LayoutDashboard],
  ['/new', 'Nouvelle recherche', PlusCircle],
  ['/searches', 'Recherches', Search],
  ['/prospects', 'Prospects', Users],
  ['/sources', 'Sources', Database],
  ['/exports', 'Exports', Download],
  ['/phones', 'Outils téléphone', Phone],
  ['/settings', 'Configuration', Cog],
];

export default function App() {
  const [theme, setTheme] = useState(localStorage.getItem('pd_theme') || 'dark');
  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    localStorage.setItem('pd_theme', theme);
  }, [theme]);

  const health = useQuery({ queryKey: ['health'], queryFn: api.health, refetchInterval: 15000, retry: false });
  const up = health.data?.status === 'ok';

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">
          <div className="logo"><PhoneCall size={18} /></div><span>Phone Discovery</span>
        </div>
        {NAV.map(([to, label, Icon]) => (
          <NavLink key={to} to={to} end={to === '/'} className={({ isActive }) => `nav ${isActive ? 'active' : ''}`}>
            <Icon size={18} /><span className="lbl">{label}</span>
          </NavLink>
        ))}
        <div className="side-foot">
          <div className="row" style={{ gap: 8 }}>
            <span className="dot" style={{ background: up ? 'var(--green)' : 'var(--red)', flex: 'none' }} />
            <span>{up ? 'API connectée' : 'API hors ligne'}</span>
          </div>
          <button className="btn ghost sm" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}>
            {theme === 'dark' ? <Sun size={14} /> : <Moon size={14} />} Thème
          </button>
        </div>
      </aside>
      <main className="main">
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/new" element={<NewSearch />} />
          <Route path="/searches" element={<Searches />} />
          <Route path="/searches/:id" element={<SearchDetail />} />
          <Route path="/prospects" element={<Prospects />} />
          <Route path="/sources" element={<Sources />} />
          <Route path="/exports" element={<Exports />} />
          <Route path="/phones" element={<Phones />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="*" element={<Navigate to="/" />} />
        </Routes>
      </main>
    </div>
  );
}