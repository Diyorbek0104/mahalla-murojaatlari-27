import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ArrowDownRight, ArrowRight, Bell, Check, ChevronDown, CircleHelp, ClipboardList,
  Clock3, FileText, Filter, LayoutDashboard, LogOut, MapPin, Menu, Plus, Search,
  ShieldCheck, Users, X
} from "lucide-react";

const API = import.meta.env.VITE_API_URL || "http://localhost:8000";
const roleNames = { resident: "Fuqaro", staff: "Mahalla xodimi", rais: "Mahalla raisi" };
const statusNames = { review: "Ko‘rib chiqilmoqda", answered: "Javob berildi", closed: "Yopildi" };
const statusClass = { review: "status-review", answered: "status-answered", closed: "status-closed" };
const categories = ["Obodonlashtirish", "Yo‘l va transport", "Kommunal xizmatlar", "Ijtimoiy masala", "Boshqa"];

async function api(path, options = {}) {
  const response = await fetch(`${API}${path}`, {
    credentials: "include",
    ...options,
    headers: { ...(options.body ? { "Content-Type": "application/json" } : {}), ...options.headers },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || data.message || "So‘rovni bajarib bo‘lmadi.");
  return data;
}

function initials(name = "") {
  return name.trim().split(/\s+/).slice(0, 2).map((part) => part[0] || "").join("").toUpperCase();
}

function Brand({ compact = false }) {
  return <div className={`brand ${compact ? "brand-compact" : ""}`}>
    <div className="brand-mark"><span></span><span></span><span></span><span></span></div>
    {!compact && <div><b>mahalla</b><small>MUROJAATLAR PORTALI</small></div>}
  </div>;
}

function Login({ onLogin, meta, authError }) {
  const [mode, setMode] = useState("resident");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [enroll, setEnroll] = useState(null);
  const [resetMode, setResetMode] = useState(false);
  const [resetToken, setResetToken] = useState(new URLSearchParams(location.search).get("token") || "");
  const [resetPassword, setResetPassword] = useState("");
  const [message, setMessage] = useState("");

  useEffect(() => {
    if (authError) setError("Google orqali kirish amalga oshmadi. OAuth sozlamalarini tekshirib, qayta urinib ko‘ring.");
  }, [authError]);

  async function submit(event) {
    event.preventDefault(); setBusy(true); setError(""); setMessage("");
    try {
      if (resetMode && resetToken) {
        await api("/api/auth/password-reset/consume", {
          method: "POST", body: JSON.stringify({ token: resetToken, password: resetPassword }),
        });
        setMessage("Parol muvaffaqiyatli yangilandi. Xodimlar kirishiga o‘ting.");
        setResetMode(false); setResetToken(""); history.replaceState({}, "", "/");
      } else if (resetMode) {
        const result = await api("/api/auth/password-reset/request", {
          method: "POST", body: JSON.stringify({ email }),
        });
        setMessage(result.message);
      } else {
        const result = await api("/api/auth/staff/login", {
          method: "POST", body: JSON.stringify({ email, password, code: code || null }),
        });
        if (result.setup_required) setEnroll(result);
        else onLogin(result.user);
      }
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  async function confirmEnrollment(event) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const result = await api("/api/auth/2fa/enroll/confirm", {
        method: "POST", body: JSON.stringify({ code }),
      });
      onLogin(result.user, result.backup_codes);
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  return <main className="auth-page">
    <div className="auth-art">
      <div className="art-glow"></div><Brand />
      <div className="art-copy">
        <div className="eyebrow"><span className="live-dot"></span> XALQ BILAN OCHIQ MULOQOT</div>
        <h1>Mahallangiz<br />uchun <em>birgalikda.</em></h1>
        <p>Taklif va muammolaringizni yuboring. Har bir murojaat tegishli mahallaga yetib boradi va uning holatini kuzatib boring.</p>
        <div className="art-stats">
          <div><b>Shaffof</b><span>holat kuzatuvi</span></div><i></i>
          <div><b>Ishonchli</b><span>xavfsiz kirish</span></div><i></i>
          <div><b>Tezkor</b><span>javob jarayoni</span></div>
        </div>
      </div>
      <div className="art-foot"><span>© 2026 Mahalla portali</span><span><ShieldCheck size={14}/> Himoyalangan ulanish</span></div>
    </div>
    <section className="auth-panel">
      <div className="auth-panel-inner">
        <div className="mobile-brand"><Brand /></div>
        {enroll ? <div className="auth-form">
          <div className="form-icon"><ShieldCheck size={23}/></div>
          <div className="eyebrow blue">BIR MARTALIK SOZLASH</div><h2>Ikki bosqichli himoya</h2>
          <p className="muted">Google Authenticator ilovasida QR orqali yoki quyidagi kalitni kiritib, hisobni ulang.</p>
          <a className="secret-link" href={enroll.otpauth_uri}>Authenticator’da ochish <ArrowRight size={15}/></a>
          <div className="secret-box"><span>MANUAL KALIT</span><code>{enroll.secret}</code></div>
          <div className="field"><label>6 xonali tasdiqlash kodi</label><input autoFocus value={code} onChange={(e)=>setCode(e.target.value)} inputMode="numeric" placeholder="000 000" /></div>
          {error && <div className="alert error">{error}</div>}
          <button className="primary-btn full" onClick={confirmEnrollment} disabled={busy}>{busy ? "Tekshirilmoqda…" : "Himoyani yoqish"} <ArrowRight size={17}/></button>
        </div> : <div className="auth-form">
          <div className="welcome"><div className="form-icon"><ShieldCheck size={23}/></div><div className="eyebrow blue">XUSH KELIBSIZ</div><h2>{resetMode ? "Parolni tiklash" : "Hisobingizga kiring"}</h2><p>{resetMode ? "Xodim emailini kiriting, tiklash havolasini yuboramiz." : "Davom etish uchun kirish turini tanlang."}</p></div>
          {!resetMode && <div className="auth-tabs">
            <button className={mode==="resident"?"active":""} onClick={()=>{setMode("resident");setError("");}}><span className="google-g">G</span> Fuqarolar</button>
            <button className={mode==="staff"?"active":""} onClick={()=>{setMode("staff");setError("");}}>Xodimlar</button>
          </div>}
          {mode === "resident" && !resetMode ? <div className="citizen-login">
            <div className="google-explain"><div className="google-circle">G</div><div><b>Google hisobingizdan foydalaning</b><span>Fuqarolar uchun parolsiz va xavfsiz kirish.</span></div></div>
            {error && <div className="alert error">{error}</div>}
            <button className="google-btn" onClick={()=>location.href=`${API}/api/auth/google/start`} disabled={!meta?.google_enabled}><span className="google-g">G</span> Google bilan kirish <ArrowRight size={17}/></button>
            {!meta?.google_enabled && <p className="hint">Google OAuth sozlamalarini backend .env faylida kiriting.</p>}
            <div className="privacy-note"><ShieldCheck size={16}/> <span>Faqat tasdiqlangan Google hisoblari qabul qilinadi. Fuqarolar akkauntida parol saqlanmaydi.</span></div>
          </div> : <form onSubmit={submit} className="login-fields">
            {!resetMode || !resetToken ? <>
              <div className="field"><label>Email manzili</label><input type="email" required autoComplete="email" value={email} onChange={(e)=>setEmail(e.target.value)} placeholder="name@example.uz"/></div>
              {mode==="staff" && !resetMode && <div className="field"><label>Parol</label><input type="password" required autoComplete="current-password" value={password} onChange={(e)=>setPassword(e.target.value)} placeholder="Parolingizni kiriting"/></div>}
              {mode==="staff" && !resetMode && <div className="field"><label>Authenticator kodi <span className="optional">yoki zaxira kod</span></label><input value={code} onChange={(e)=>setCode(e.target.value)} autoComplete="one-time-code" placeholder="TOTP kodi (ilk kirishda bo‘sh qoldiring)"/></div>}
              {mode==="staff" && !resetMode && <div className="forgot-row"><button type="button" className="text-btn" onClick={()=>{setResetMode(true);setError("");}}>Parol esdan chiqdimi?</button></div>}
            </> : <div className="field"><label>Yangi parol</label><input type="password" required minLength="10" value={resetPassword} onChange={(e)=>setResetPassword(e.target.value)} placeholder="Kamida 10 belgi"/></div>}
            {error && <div className="alert error">{error}</div>}{message && <div className="alert success">{message}</div>}
            <button className="primary-btn full" disabled={busy}>{busy ? "Yuborilmoqda…" : resetMode ? (resetToken?"Parolni yangilash":"Tiklash havolasini yuborish") : "Xavfsiz kirish"} <ArrowRight size={17}/></button>
            {resetMode && <button className="text-btn back-link" type="button" onClick={()=>{setResetMode(false);setError("");setMessage("");}}>← Kirishga qaytish</button>}
          </form>}
          <div className="auth-foot"><span>Yordam kerakmi?</span> <a href="mailto:yordam@mahalla.uz">Biz bilan bog‘laning</a></div>
        </div>}
      </div>
    </section>
  </main>;
}

function StatCard({ label, value, note, icon: Icon, tone }) {
  return <div className="stat-card"><div className={`stat-icon ${tone}`}><Icon size={19}/></div><div className="stat-label">{label}</div><div className="stat-value">{value}</div><div className="stat-note">{note}</div></div>;
}

function App() {
  const [user, setUser] = useState(null);
  const [meta, setMeta] = useState(null);
  const [complaints, setComplaints] = useState([]);
  const [users, setUsers] = useState([]);
  const [sessions, setSessions] = useState([]);
  const [audit, setAudit] = useState([]);
  const [tab, setTab] = useState("overview");
  const [profileMenu, setProfileMenu] = useState(false);
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [modal, setModal] = useState(false);
  const [detail, setDetail] = useState(null);
  const [toast, setToast] = useState("");
  const [busy, setBusy] = useState(false);
  const [mobileNav, setMobileNav] = useState(false);
  const [backupCodes, setBackupCodes] = useState([]);
  const [staffForm, setStaffForm] = useState({ email:"", full_name:"", password:"", mahalla_id:"" });
  const [complaintForm, setComplaintForm] = useState({ subject:"", category:categories[0], description:"", mahalla_id:"" });
  const [authError, setAuthError] = useState(new URLSearchParams(location.search).get("auth_error"));

  const refresh = useCallback(async (activeUser = user) => {
    if (!activeUser) return;
    const data = await api("/api/complaints");
    setComplaints(data.complaints);
    if (activeUser.role === "rais") {
      const [u, a, s] = await Promise.all([api("/api/admin/users"), api("/api/admin/audit"), api("/api/admin/sessions")]);
      setUsers(u.users); setAudit(a.events); setSessions(s.sessions);
    }
  }, [user]);
  useEffect(() => {
    api("/api/meta").then(setMeta).catch(()=>setMeta({mahallas:[],google_enabled:false}));
    api("/api/auth/me").then(async (data)=>{setUser(data.user); await refresh(data.user);}).catch(()=>{});
  }, []);
  useEffect(()=>{ if(authError){setToast("Google orqali kirish amalga oshmadi. Qayta urinib ko‘ring.");history.replaceState({}, "", "/");}},[authError]);
  useEffect(()=>{if(toast){const t=setTimeout(()=>setToast(""),4000);return()=>clearTimeout(t);}},[toast]);
  const filtered = useMemo(()=>complaints.filter((item)=>{
    const matchesStatus = filter==="all" || item.status===filter;
    const q=search.toLowerCase();
    return matchesStatus && (!q || [item.subject,item.reference,item.mahalla,item.resident_name].join(" ").toLowerCase().includes(q));
  }),[complaints,filter,search]);
  const stats = useMemo(()=>({
    all: complaints.length, review: complaints.filter(x=>x.status==="review").length,
    answered: complaints.filter(x=>x.status==="answered").length, closed: complaints.filter(x=>x.status==="closed").length,
  }),[complaints]);

  async function loggedIn(nextUser, codes=[]) {
    setUser(nextUser); setBackupCodes(codes); setTab("overview");
    if(codes.length) setToast("Zaxira kodlarini hozir saqlab qo‘ying.");
    await refresh(nextUser);
  }
  async function signOut(all=false) {
    try { await api(all?"/api/auth/logout-all":"/api/auth/logout",{method:"POST"}); }
    finally { setUser(null); setComplaints([]); setUsers([]); setAudit([]); }
  }
  async function submitComplaint(event) {
    event.preventDefault(); setBusy(true);
    try {
      const result=await api("/api/complaints",{method:"POST",body:JSON.stringify(complaintForm)});
      setModal(false); setComplaintForm({subject:"",category:categories[0],description:"",mahalla_id:""});
      setToast(`Murojaat yuborildi · ${result.reference}`); await refresh();
    } catch(e){setToast(e.message);} finally{setBusy(false);}
  }
  async function updateComplaint(item, status) {
    try {
      await api(`/api/complaints/${item.id}`,{method:"PATCH",body:JSON.stringify({status,staff_comment:item.staff_comment||""})});
      setToast("Murojaat holati yangilandi."); await refresh();
      const next=await api(`/api/complaints/${item.id}`); setDetail(next);
    } catch(e){setToast(e.message);}
  }
  async function createStaff(event) {
    event.preventDefault(); setBusy(true);
    try {
      await api("/api/admin/staff",{method:"POST",body:JSON.stringify(staffForm)});
      setStaffForm({email:"",full_name:"",password:"",mahalla_id:""});
      setToast("Xodim akkaunti yaratildi."); await refresh();
    } catch(e){setToast(e.message);} finally{setBusy(false);}
  }
  async function setRole(person, role) {
    try {
      await api(`/api/admin/users/${person.id}/role`,{method:"PATCH",body:JSON.stringify({role})});
      setToast("Foydalanuvchi roli yangilandi."); await refresh();
    } catch(e){setToast(e.message);}
  }
  async function setActive(person, active) {
    try {
      await api(`/api/admin/users/${person.id}/status`,{method:"PATCH",body:JSON.stringify({active})});
      setToast(active?"Akkaunt faollashtirildi.":"Akkaunt bloklandi va sessiyalari bekor qilindi.");
      await refresh();
    } catch(e){setToast(e.message);}
  }
  async function openDetail(item) {
    try { setDetail(await api(`/api/complaints/${item.id}`)); }
    catch(e){setToast(e.message);}
  }

  if(!user) return <Login onLogin={loggedIn} meta={meta} authError={authError}/>;
  const staffView=user.role==="staff", adminView=user.role==="rais";
  const title = tab==="overview" ? "Bosh sahifa" : tab==="complaints" ? "Murojaatlar" : tab==="team" ? "Xodimlar" : "Audit jurnali";
  return <div className="app-shell">
    <aside className={`sidebar ${mobileNav?"open":""}`}>
      <div className="side-brand"><Brand/><button className="icon-btn side-close" onClick={()=>setMobileNav(false)}><X/></button></div>
      <div className="side-label">ISH JOYI</div>
      <button className={`nav-item ${tab==="overview"?"selected":""}`} onClick={()=>{setTab("overview");setMobileNav(false)}}><LayoutDashboard size={18}/> Bosh sahifa</button>
      <button className={`nav-item ${tab==="complaints"?"selected":""}`} onClick={()=>{setTab("complaints");setMobileNav(false)}}><ClipboardList size={18}/> Murojaatlar <span className="nav-count">{stats.all}</span></button>
      {adminView && <>
        <div className="side-label side-gap">BOSHQARUV</div>
        <button className={`nav-item ${tab==="team"?"selected":""}`} onClick={()=>setTab("team")}><Users size={18}/> Xodimlar</button>
        <button className={`nav-item ${tab==="audit"?"selected":""}`} onClick={()=>setTab("audit")}><ShieldCheck size={18}/> Audit jurnali</button>
      </>}
      <div className="side-spacer"></div>
      <div className="side-help"><div className="help-icon"><CircleHelp size={18}/></div><b>Yordam kerakmi?</b><p>Portal bo‘yicha savollaringiz bo‘lsa, bizga yozing.</p><a href="mailto:yordam@mahalla.uz">Yordam markazi <ArrowRight size={13}/></a></div>
      <div className="side-user">
        <div className="avatar">{initials(user.full_name)}</div><div className="user-text"><b>{user.full_name}</b><span>{roleNames[user.role]}</span></div>
        <button className="icon-btn" title="Chiqish" onClick={()=>signOut()}><LogOut size={17}/></button>
      </div>
    </aside>
    {mobileNav&&<div className="mobile-scrim" onClick={()=>setMobileNav(false)}></div>}
    <main className="main-area">
      <header className="topbar"><div className="top-left"><button className="icon-btn menu-btn" onClick={()=>setMobileNav(true)}><Menu size={20}/></button><span className="crumb">Portal</span><span className="crumb-sep">/</span><b>{title}</b></div>
        <div className="top-actions">{user.mahalla&&<div className="location-pill"><MapPin size={14}/>{user.mahalla}</div>}<button className="icon-btn notification"><Bell size={18}/><i></i></button><div className="top-divider"></div><div className="profile-wrap"><button className="top-profile" onClick={()=>setProfileMenu(!profileMenu)} aria-expanded={profileMenu} aria-label="Profil menyusi"><div className="avatar small">{initials(user.full_name)}</div><ChevronDown size={14}/></button>{profileMenu&&<div className="profile-menu"><b>{user.full_name}</b><span>{roleNames[user.role]}</span><button onClick={()=>{setProfileMenu(false);signOut(true)}}><LogOut size={15}/> Barcha qurilmalardan chiqish</button></div>}</div></div></header>
      <div className="content">
        <div className="page-heading"><div><div className="date-line">{new Intl.DateTimeFormat("uz-UZ",{weekday:"long",day:"numeric",month:"long",year:"numeric"}).format(new Date())}</div><h1>{tab==="overview"?`Assalomu alaykum, ${user.full_name.split(" ")[0]}`:title}<span className="wave">✦</span></h1><p>{user.role==="resident"?"Murojaatlaringizni bir joyda kuzatib boring.":user.role==="staff"?"Mahallangiz murojaatlarini ko‘rib chiqing va holatini yangilang.":"Mahalla murojaatlari va foydalanuvchilarini boshqaring."}</p></div>
          {user.role==="resident"&&<button className="primary-btn" onClick={()=>setModal(true)}><Plus size={17}/> Murojaat yuborish</button>}
        </div>
        {backupCodes.length>0&&<div className="backup-banner"><div><b>Zaxira kodlarini saqlang</b><span>Har biri bir martalik. Bu oynani yopgach qayta ko‘rsatilmaydi.</span><code>{backupCodes.join("   ")}</code></div><button className="icon-btn" onClick={()=>setBackupCodes([])}><X size={18}/></button></div>}
        {tab==="overview"&&<><div className="stats-grid">
          <StatCard label="Jami murojaatlar" value={stats.all} note="Ko‘rinishingiz mumkin bo‘lgan" icon={FileText} tone="blue"/>
          <StatCard label="Ko‘rib chiqilmoqda" value={stats.review} note="Jarayonda" icon={Clock3} tone="amber"/>
          <StatCard label="Javob berilgan" value={stats.answered} note="Fuqaroga javob yo‘llangan" icon={Check} tone="green"/>
          <StatCard label="Yopilgan" value={stats.closed} note="Yakunlangan murojaatlar" icon={ArrowDownRight} tone="purple"/>
        </div>
        <section className="section-card"><div className="section-heading"><div><h2>So‘nggi murojaatlar</h2><p>Eng yangi kelib tushgan murojaatlar</p></div><button className="text-link" onClick={()=>setTab("complaints")}>Barchasini ko‘rish <ArrowRight size={15}/></button></div><ComplaintTable items={complaints.slice(0,5)} onOpen={openDetail}/></section>
        <div className="bottom-grid"><section className="section-card mini-card"><div className="section-heading"><div><h2>Jarayon haqida</h2><p>Murojaat qanday ko‘rib chiqiladi</p></div><ShieldCheck className="muted-icon" size={20}/></div><div className="process-list"><div><span className="process-number active">1</span><div><b>Murojaat yuboriladi</b><small>Ariza tegishli mahallaga yetkaziladi</small></div></div><div><span className="process-number">2</span><div><b>Mas’ul xodim ko‘rib chiqadi</b><small>Holat o‘zgarishi bilan kuzatishingiz mumkin</small></div></div><div><span className="process-number">3</span><div><b>Javob taqdim etiladi</b><small>Natija murojaat sahifasida ko‘rinadi</small></div></div></div></section>
          <section className="notice-card"><div className="notice-graphic"><div></div><span></span><i></i></div><div className="eyebrow blue">BIZ BILAN OCHIQ MULOQOT</div><h3>Fikringiz muhim.</h3><p>Mahallangizni yanada obod qilishga o‘z hissangizni qo‘shing. Taklifingiz biz uchun qadrlidir.</p>{user.role==="resident"&&<button className="secondary-btn" onClick={()=>setModal(true)}>Murojaat yuborish <ArrowRight size={15}/></button>}</section></div></>}
        {tab==="complaints"&&<section className="section-card full-section"><div className="section-heading"><div><h2>Barcha murojaatlar</h2><p>{filtered.length} ta murojaat ro‘yxatda</p></div>{user.role==="resident"&&<button className="primary-btn small-btn" onClick={()=>setModal(true)}><Plus size={16}/> Yangi murojaat</button>}</div>
          <div className="table-tools"><div className="search-box"><Search size={16}/><input value={search} onChange={e=>setSearch(e.target.value)} placeholder="Murojaat qidirish..."/></div><div className="filter-box"><Filter size={15}/><select value={filter} onChange={e=>setFilter(e.target.value)}><option value="all">Barcha holatlar</option>{Object.entries(statusNames).map(([v,n])=><option key={v} value={v}>{n}</option>)}</select></div></div>
          <ComplaintTable items={filtered} onOpen={openDetail}/></section>}
        {tab==="team"&&adminView&&<div className="team-layout"><section className="section-card full-section"><div className="section-heading"><div><h2>Foydalanuvchilar</h2><p>Rollarni boshqaring. O‘z rolingizni o‘zgartira olmaysiz.</p></div></div>                <div className="team-list">{users.map(person=><div className="team-row" key={person.id}><div className="avatar">{initials(person.full_name)}</div><div className="team-person"><b>{person.full_name}</b><span>{person.email} {person.mahalla?`· ${person.mahalla}`:""}</span></div><span className={`role-chip role-${person.role}`}>{roleNames[person.role]}</span>{person.id!==user.id&&person.role!=="rais"?<button className={`active-pill ${person.active?"":"inactive"} active-button`} onClick={()=>setActive(person,!person.active)}>{person.active?"Bloklash":"Faollashtirish"}</button>:<span className={`active-pill ${person.active?"":"inactive"}`}>{person.active?"Faol":"Nofaol"}</span>}{person.id!==user.id&&person.role==="staff"&&<select className="role-select" value={person.role} onChange={e=>setRole(person,e.target.value)}><option value="staff">Xodim</option><option value="resident">Fuqaro</option></select>}</div>)}</div>
          <div className="session-panel"><div className="section-heading"><div><h2>Faol sessiyalar</h2><p>Oxirgi 30 daqiqada ishlatilgan qurilmalar</p></div><span className="session-total">{sessions.length}</span></div>{sessions.length?sessions.map((s,i)=><div className="session-row" key={`${s.user_id}-${s.created_at}-${i}`}><div className="session-live"></div><div><b>{s.full_name}</b><span>{s.email}</span></div><time>Faol: {new Date(s.last_seen*1000).toLocaleString("uz-UZ")}</time></div>):<div className="session-empty">Hozir faol sessiyalar yo‘q.</div>}</div></section>
          <section className="section-card create-staff"><div className="section-heading"><div><h2>Xodim qo‘shish</h2><p>Yangi xodim parol + TOTP bilan kiradi.</p></div></div><form onSubmit={createStaff}><div className="field"><label>To‘liq ism</label><input required value={staffForm.full_name} onChange={e=>setStaffForm({...staffForm,full_name:e.target.value})}/></div><div className="field"><label>Email</label><input type="email" required value={staffForm.email} onChange={e=>setStaffForm({...staffForm,email:e.target.value})}/></div><div className="field"><label>Mahalla</label><select required value={staffForm.mahalla_id} onChange={e=>setStaffForm({...staffForm,mahalla_id:e.target.value})}><option value="">Tanlang</option>{meta?.mahallas.map(m=><option key={m.id} value={m.id}>{m.name}</option>)}</select></div><div className="field"><label>Vaqtinchalik parol</label><input type="password" minLength="10" required value={staffForm.password} onChange={e=>setStaffForm({...staffForm,password:e.target.value})}/></div><button className="primary-btn full" disabled={busy}>Xodim yaratish <ArrowRight size={16}/></button></form></section></div>}
        {tab==="audit"&&adminView&&<section className="section-card full-section"><div className="section-heading"><div><h2>Xavfsizlik auditi</h2><p>Kirishlar, ruxsat rad etilishi va muhim amallar · oxirgi 200 ta yozuv</p></div><ShieldCheck className="muted-icon"/></div><div className="audit-list">{audit.map(event=><div className="audit-row" key={event.id}><span className={`audit-dot outcome-${event.outcome}`}></span><div className="audit-main"><b>{event.action.replaceAll("_"," ")}</b><span>{event.email||"Noma’lum foydalanuvchi"} · {event.resource_type}{event.resource_id?` #${event.resource_id.slice(0,8)}`:""}</span></div><span className={`audit-outcome outcome-text-${event.outcome}`}>{event.outcome==="success"?"Muvaffaqiyat":event.outcome==="denied"?"Rad etildi":"Xato"}</span><time>{new Date(event.occurred_at*1000).toLocaleString("uz-UZ")}</time></div>)}</div></section>}
      </div>
      <footer className="app-footer"><span>© 2026 Mahalla murojaatlari portali</span><span><ShieldCheck size={14}/> Ma’lumotlaringiz himoyalangan</span></footer>
    </main>
    {modal&&<div className="modal-backdrop" onMouseDown={e=>e.target===e.currentTarget&&setModal(false)}><div className="modal-card"><div className="modal-head"><div><div className="eyebrow blue">FUQARO MUROJAATI</div><h2>Yangi murojaat</h2><p>Muammo yoki taklifingizni batafsil yozing.</p></div><button className="icon-btn" onClick={()=>setModal(false)}><X size={20}/></button></div><form onSubmit={submitComplaint}><div className="field"><label>Mahalla</label><select required value={complaintForm.mahalla_id} onChange={e=>setComplaintForm({...complaintForm,mahalla_id:e.target.value})}><option value="">Mahallangizni tanlang</option>{meta?.mahallas.map(m=><option key={m.id} value={m.id}>{m.name} — {m.district}</option>)}</select></div><div className="field"><label>Murojaat mavzusi</label><input required minLength="5" maxLength="160" value={complaintForm.subject} onChange={e=>setComplaintForm({...complaintForm,subject:e.target.value})} placeholder="Masalan: Ko‘chadagi chiroqlar ishlamayapti"/></div><div className="field"><label>Yo‘nalish</label><select value={complaintForm.category} onChange={e=>setComplaintForm({...complaintForm,category:e.target.value})}>{categories.map(c=><option key={c}>{c}</option>)}</select></div><div className="field"><label>Batafsil ma’lumot</label><textarea rows="4" required minLength="10" maxLength="5000" value={complaintForm.description} onChange={e=>setComplaintForm({...complaintForm,description:e.target.value})} placeholder="Vaziyatni batafsil tushuntiring..."/></div><div className="modal-actions"><button type="button" className="secondary-btn" onClick={()=>setModal(false)}>Bekor qilish</button><button className="primary-btn" disabled={busy}>{busy?"Yuborilmoqda…":"Murojaatni yuborish"} <ArrowRight size={16}/></button></div></form></div></div>}
    {detail&&<div className="modal-backdrop" onMouseDown={e=>e.target===e.currentTarget&&setDetail(null)}><div className="modal-card detail-modal"><div className="modal-head"><div><div className="eyebrow blue">{detail.reference}</div><h2>{detail.subject}</h2><p>{detail.mahalla} · {new Date(detail.created_at*1000).toLocaleDateString("uz-UZ")}</p></div><button className="icon-btn" onClick={()=>setDetail(null)}><X size={20}/></button></div><div className="detail-meta"><span className={`status-pill ${statusClass[detail.status]}`}>{statusNames[detail.status]}</span><span>{detail.category}</span><span>{detail.resident_name}</span></div><p className="detail-description">{detail.description}</p>{detail.staff_comment&&<div className="comment-box"><b>Xodim izohi</b><p>{detail.staff_comment}</p></div>}{user.role!=="resident"&&<div className="detail-actions"><label>Holatni o‘zgartirish</label><div className="field comment-field"><label htmlFor="staff-comment">Xodim izohi / javobi</label><textarea id="staff-comment" rows="3" maxLength="2000" value={detail.staff_comment||""} onChange={e=>setDetail({...detail,staff_comment:e.target.value})} placeholder="Fuqaro uchun izoh yoki javob yozing"/></div><div>{Object.entries(statusNames).map(([s,name])=><button key={s} onClick={()=>updateComplaint(detail,s)} className={`status-action ${detail.status===s?"chosen":""}`}>{name}</button>)}</div></div>}</div></div>}
    {toast&&<div className="toast"><Check size={17}/>{toast}<button onClick={()=>setToast("")}><X size={15}/></button></div>}
  </div>;
}

function ComplaintTable({ items, onOpen }) {
  if(!items.length) return <div className="empty-state"><div><ClipboardList size={23}/></div><b>Hozircha murojaatlar yo‘q</b><span>Yangi murojaatlar kelganda shu yerda ko‘rinadi.</span></div>;
  return <div className="table-wrap"><table><thead><tr><th>MUROJAAT</th><th>MAHALLA / MUALLIF</th><th>SANA</th><th>HOLATI</th><th></th></tr></thead><tbody>{items.map(item=><tr key={item.id} onClick={()=>onOpen(item)}><td><div className="complaint-title">{item.subject}</div><span className="ref-no">{item.reference} · {item.category}</span></td><td><div className="table-main">{item.mahalla}</div><span className="table-sub">{item.resident_name}</span></td><td><span className="table-date">{new Date(item.created_at*1000).toLocaleDateString("uz-UZ",{day:"numeric",month:"short",year:"numeric"})}</span></td><td><span className={`status-pill ${statusClass[item.status]}`}><i></i>{statusNames[item.status]}</span></td><td><button className="row-arrow"><ArrowRight size={16}/></button></td></tr>)}</tbody></table></div>;
}

export default App;
