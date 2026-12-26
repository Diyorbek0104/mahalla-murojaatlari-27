# Mahalla murojaatlari portali — 27-variant

QOBILOV DIYORBEK HAMID O‘G‘LI · AMIT-KUN-AX-UZ-2402
Backend: Python / FastAPI / SQLite · Frontend: React / Vite

Mahalla muammolari va takliflarini yuborish hamda ko‘rib chiqishni boshqarish uchun ishga tayyor o‘quv loyihasi. Fuqaro faqat Google orqali, xodim esa parol va TOTP bilan autentifikatsiya qilinadi. Vakolatlar brauzer interfeysida emas, har bir tegishli API endpointida tekshiriladi.

## Demo

![Mahalla murojaatlari portali demo](docs/demo/mahalla-demo.png)

[Demo video](docs/demo/mahalla-demo.mp4)

## Public Render deploy

1. GitHub repository’ni Render akkauntiga ulang.
2. Render’da **New → Blueprint** ni tanlab, repository’dagi `render.yaml` faylini deploy qiling.
3. Render sizga beradigan HTTPS URL ni quyidagi o‘zgaruvchilarga kiriting:
   - `FRONTEND_URL=https://<service>.onrender.com`
   - `BACKEND_URL=https://<service>.onrender.com`
   - `GOOGLE_REDIRECT_URI=https://<service>.onrender.com/api/auth/google/callback`
4. Google Cloud Console’da Web application uchun Authorized JavaScript origin va redirect URI ga yuqoridagi HTTPS manzillarni qo‘shing.
5. `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `BOOTSTRAP_RAIS_EMAIL` ni Render Environment bo‘limiga kiriting.
6. Render’da birinchi deploydan keyin backend `/api/health` javobini tekshiring.

SQLite Render diskga yozilishi uchun Render’da persistent disk qo‘shish tavsiya qilinadi; bepul ephemeral disk deploy/holdlashda ma’lumotni saqlamasligi mumkin. `.env`, OAuth secret va rais parolini GitHub’ga yuklamang.

## Tez ishga tushirish (Windows PowerShell)

Talablar: Python 3.10+, Node.js 20+ va npm.

### 1. Backend

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

`.env` faylida quyidagilarni sozlang:

1. TOTP ma’lumotlarini shifrlash kalitini yarating:

   ```powershell
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

   Natijani `APP_ENCRYPTION_KEY` qiymati sifatida kiriting.
2. `BOOTSTRAP_RAIS_EMAIL`, `BOOTSTRAP_RAIS_NAME` va kamida 10 belgili, taxmin qilish qiyin `BOOTSTRAP_RAIS_PASSWORD` ni kiriting. Dastlabki rais faqat bo‘sh bazaga birinchi ishga tushishda yaratiladi.
3. Google OAuth qiymatlarini keyingi bo‘limdagi kabi kiriting. Google sozlanmaguncha fuqaro login’i ishlamaydi; xodim/rais kabineti lokalda ishlashi mumkin.
4. Parol tiklash xatlari uchun SMTP qiymatlarini kiriting. SMTP bo‘lmasa, parolni tiklash havolasi emailga yuborilmaydi.
5. Lokal HTTP sinovida `COOKIE_SECURE=false` qoladi. HTTPS production deploy’da `COOKIE_SECURE=true` qiling; `FRONTEND_URL`, `BACKEND_URL` va OAuth redirect manzillarini ommaviy HTTPS manzillarga almashtiring.

Serverni ishga tushiring:

```powershell
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

API: <http://localhost:8000>, interaktiv hujjat: <http://localhost:8000/docs>. Birinchi startup SQLite bazasi va namunaviy mahallalarni yaratadi. Fayl: `backend/data/mahalla.db`.

### 2. Google OAuth (fuqarolar)

Google Cloud Console’da OAuth 2.0 Web application client yarating.

- Authorized redirect URI: `http://localhost:8000/api/auth/google/callback`
- `GOOGLE_CLIENT_ID` va `GOOGLE_CLIENT_SECRET` ni backend `.env` fayliga kiriting.
- `GOOGLE_REDIRECT_URI=http://localhost:8000/api/auth/google/callback`
- OIDC `openid email profile` scope server tomonidan so‘raladi.
- Production’da redirect URI’ni aynan production callback manzili bilan almashtiring.

Faqat Google’dan tasdiqlangan email olgan foydalanuvchi fuqaro sifatida kiradi. Google identifikatori va email mosligi tekshiriladi; xodim/rais emaili bilan Google orqali kirishga ruxsat yo‘q.

### 3. Frontend

Yangi terminalda:

```powershell
cd frontend
npm install
npm run dev
```

Ilova: <http://localhost:5173>. Backend `FRONTEND_URL` qiymati shu manzil bilan mos bo‘lishi shart. API manzilini o‘zgartirish kerak bo‘lsa `frontend/.env` faylida `VITE_API_URL=http://localhost:8000` belgilang.

### 4. Build va test

Backend testlari (`backend` papkasida):

```powershell
.\.venv\Scripts\Activate.ps1
pytest -q
```

React production build (`frontend` papkasida):

```powershell
npm run build
```

## Rollar, ruxsatlar va ABAC

| Rol | Murojaat yaratish | Murojaatni o‘qish | Holat/izohni yangilash | Foydalanuvchilar, rollar, audit |
|---|---|---|---|---|
| Fuqaro (`resident`) | Ha | Faqat o‘zi yuborgan | Yo‘q | Yo‘q |
| Mahalla xodimi (`staff`) | Yo‘q | Faqat o‘z mahallasidagi | Faqat o‘z mahallasidagi | Yo‘q |
| Rais (`rais`) | Yo‘q | Barcha mahallalar | Barcha mahallalar | Boshqaradi |

**ABAC:** murojaatni o‘qishga ruxsat `rais` bo‘lsa yoki (`staff` va `user.mahalla_id == complaint.mahalla_id`) yoki (`resident` va `user.id == complaint.resident_id`) bo‘lganda beriladi. Yangilash faqat xodimning mahallasi mos bo‘lsa yoki foydalanuvchi rais bo‘lsa ruxsat etiladi. Murojaat ID sini almashtirib qilingan IDOR so‘roviga 404 qaytariladi va auditga `denied` yoziladi.

**Deny-by-default:** himoyalangan API haqiqiy server sessiyasini talab qiladi. Har bir endpoint rol va obyekt egasi/mahalla chegarasini tekshiradi. Qolgan rol-amal juftliklariga ruxsat berilmaydi.

Rais xodim yaratishi, xodim rolini fuqaro qilib pasaytirishi, akkauntni bloklashi/ochishi va faol sessiyalarni ko‘rishi mumkin. O‘z akkauntini bloklash, o‘z rolini o‘zgartirish va rais rolini berish/olish serverda rad etiladi. Xodim fuqaro roliga tushirilganda parol va TOTP ma’lumotlari o‘chiriladi, barcha sessiyalari bekor qilinadi.

## Autentifikatsiya va sessiya

- **Fuqarolar:** Google OAuth 2.0 Authorization Code + PKCE (S256); `state` cookie va bir martalik challenge, Google JWKS imzosi, `iss`, `aud`, `exp`, `nonce`, `email_verified` serverda tekshiriladi. Oqim `backend/app/main.py` dagi `google_start` va `google_callback` endpointlarida.
- **Xodim/rais:** bcrypt cost 12; kamida 10 belgi, eng ko‘pi 72 UTF-8 bayt va keng tarqalgan parollarga qarshi tekshiruv; ketma-ket 5 xato urinishdan keyin 15 daqiqaga bloklanadi.
- **TOTP:** to‘g‘ri paroldan keyin birinchi kirishda TOTP sozlash majburiy. Authenticator kodi yoki bir martalik zaxira kod bilan kiriladi. TOTP siri Fernet bilan shifrlanadi; zaxira kodlar xeshlangan.
- **Parolni tiklash:** xodim/rais uchun email orqali 15 daqiqalik bir martalik token. Javob email mavjudligini oshkor qilmaydi; resetdan so‘ng barcha eski sessiyalar bekor qilinadi.
- **Sessiya:** tasodifiy opaque cookie; SQLite’da faqat token xeshi saqlanadi. Cookie `HttpOnly`, `SameSite=Lax`, production’da `Secure`; login yangi token beradi, 30 daqiqa faolsizlik yoki 12 soat absolute muddatda tugaydi. Chiqish bitta sessiyani, profil menyusidagi funksiya barcha sessiyalarni bekor qiladi. JWT ishlatilmaydi.
- **CSRF:** yozuvchi API so‘rovlari `Origin` ni `FRONTEND_URL` bilan taqqoslaydi; CORS faqat sozlangan origin’ga ruxsat beradi.
- **Audit:** kirish/chiqish, xato urinish, rol o‘zgarishi, admin amali va rad etilgan so‘rov vaqt, foydalanuvchi, IP, natija bilan yoziladi. Audit jadvalidagi update/delete SQLite trigger bilan taqiqlangan. Parol, token, OTP, maxfiy kalit yozilmaydi. Google client secret faqat `.env` faylida.

## Xavfsizlik sinovlari ro‘yxati (T1–T12)

API endpointlarini faqat o‘zingizning `localhost` muhitingizda tekshiring. `pytest -q` mahalla chegarasi, IDOR va fuqaroning parol bilan kira olmasligini tekshiradi.

| Sinov | Amal | Kutilgan natija |
|---|---|---|
| T1 IDOR | Boshqa mahalla yoki fuqaroning murojaat ID sini `/api/complaints/{id}` ga qo‘yish | 404; ma’lumot oshkor bo‘lmaydi, audit `denied` |
| T2 Vertikal huquq oshirish | Fuqaro sessiyasi bilan `/api/admin/users` so‘rash | 403; ruxsat rad etiladi |
| T3 Gorizontal huquq oshirish | Boshqa mahalla xodimi bilan murojaatni yangilash | 404; o‘zgarish qilinmaydi |
| T4 Mass assignment | Murojaat yaratish payload’iga `role`, `resident_id`, `status` qo‘shish | Maydonlar API tomonidan e’tiborsiz qoldiriladi; server egani va holatni o‘zi belgilaydi |
| T5 Brute force | Bir email/IP bilan noto‘g‘ri parolni 5 marta yuborish | 15 daqiqaga HTTP 429; parol auditga yozilmaydi |
| T6 Session fixation | Login’dan oldingi/keyingi `mahalla_session` cookie’larni solishtirish | Login’da yangi tasodifiy cookie beriladi |
| T7 Logout | Chiqishdan keyin eski cookie bilan `/api/auth/me` so‘rash | 401; server sessiyani bekor qilgan |
| T8 OAuth state | Google callback’ga state’siz yoki boshqa state berish | Kirish berilmaydi; foydalanuvchi belgilangan frontend manziliga qaytadi |
| T9 Soxta ID token | Boshqa client, muddati o‘tgan yoki imzosi noto‘g‘ri token | Token tekshiruvi rad etadi; sessiya berilmaydi |
| T10 Open redirect | `next` yoki callback’da tashqi URL berish | Redirect faqat belgilangan `FRONTEND_URL` ga; ixtiyoriy `next` ishlatilmaydi |
| T11 CSRF | Boshqa Origin’dan POST/PATCH yuborish | Origin/CORS tekshiruvi bilan 403 |
| T12 Variant ABAC | Boshqa mahallaga biriktirilgan xodim bilan murojaatni ko‘rish/o‘zgartirish | 404, o‘zgarishsiz, audit `denied` |

## Ma’lumotlar bazasining asosiy jadvallari

`users`, `mahallas`, `complaints`, `sessions`, `challenges`, `login_attempts`, `backup_codes`, `reset_tokens`, `audit_log`. Jadvallar foreign key bilan bog‘langan; session/reset/challenge yozuvlari muddatli. Bo‘sh bazaga 6 ta namunaviy mahalla qo‘shiladi.

## Namoyish tartibi

1. Rais `.env` orqali ilk bor yaratiladi, portalda xodim akkaunti va mahalla biriktiriladi.
2. Xodim email/parol bilan kirib TOTP Authenticator’ni ulaydi; keyingi kirishda TOTP talab qilinadi.
3. Google OAuth’ni sozlab, fuqaro sifatida kirib mahalla tanlang va murojaat yuboring.
4. Fuqaro boshqa fuqaroning murojaatini o‘zgartira olmasligini, xodim esa faqat o‘z mahallasini ko‘rishi va tahrirlashini sinang.
5. Rais’ning “Xodimlar” va “Audit jurnali” bo‘limlarini, o‘z rolini oshira olmasligini ko‘rsating.
6. `/docs` yoki testlar orqali T5/T7/T8/T11/T12 ni namoyish qiling.

> Bu lokal o‘quv loyihasi. Production uchun HTTPS, ishonchli SMTP, alohida kuchli Fernet kaliti, zaxira nusxa va server himoyasi zarur. `.env` hamda `backend/data` ichidagi maxfiy qiymatlarni Git/ZIP’ga qo‘shmang. Rais paroli faqat dastlabki sozlashda ishlatiladi va `.env` ichida himoyalanishi kerak.
