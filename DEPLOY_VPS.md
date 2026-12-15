# 🚀 SMC Terminal على VPS — البوت يخدم 24/7 بلا PC ديالك

## الفكرة
الـ VPS هو PC صغير فالإنترنت خدام 24/7. ملي كتحطو فيه، السيرفر كيخدم بوحدو،
كيحلل السوق، وكيصيفط ليك Signals فـ Telegram — حتى إلا طفيتي الـ PC ديالك.

---

## الخطوة 1: شري VPS (5 دقائق)
أرخص وأسهل خيارات (Ubuntu 24.04، على الأقل 1GB RAM — 2GB أحسن):
- **Hetzner** (الأرخص، ~€4–5/شهر): hetzner.com → Cloud → CX22 → Ubuntu 24.04
- **Oracle Cloud Free Tier** (فابور): cloud.oracle.com → Always Free ARM (حسب التوفر)
- **Contabo / DigitalOcean / Vultr**: نفس الفكرة، ~€5/شهر

ملي تسجل، غادي يعطيوك:
- **IP Address** (مثال: 203.0.113.10)
- **User**: `root` ولا `ubuntu`
- **Password** ولا SSH Key

## الخطوة 2: صيفط الملفات للـ VPS
من الـ PC ديالك (PowerShell)، صيفط ملف مضغوط ديال المشروع كامل
(بلا `.venv` وبلا `tools`):
```powershell
cd "C:\Users\Zack\Desktop\SMT DAY TRADER"
Compress-Archive -Path backend,frontend,strategies,deploy,.env.example,requirements.txt -DestinationPath smc.zip -Force
scp smc.zip root@YOUR_VPS_IP:/root/
```
بدل `YOUR_VPS_IP` بالـ IP الحقيقي ديالك.

## الخطوة 3: التثبيت فالـ VPS (دخول SSH)
```bash
ssh root@YOUR_VPS_IP
apt-get install -y unzip
mkdir -p /opt/smc && cd /opt/smc && unzip /root/smc.zip
cd /opt/smc
sudo bash deploy/install.sh
```

## الخطوة 4: حط مفاتيح Telegram ديالك
```bash
nano /opt/smc/.env
```
عمر: `TELEGRAM_TOKEN` و `TELEGRAM_CHAT_ID` (نفس القيم اللي عندك فالـ PC).
⚠️ **ماتصيفطش هاد المفاتيح لشي واحد، وما تحطهمش فـ GitHub.**

## الخطوة 5: شعل البوت
```bash
sudo systemctl start smc-terminal
sudo systemctl status smc-terminal      # خاصو يبان active (running)
journalctl -u smc-terminal -f           # Logs مباشرة (Ctrl+C للخروج)
```

## الخطوة 6: افتح الداشبورد
من التليفون ولا الـ PC:
```
http://YOUR_VPS_IP:8000
```
خاصك تلقى الشارت خدام والـ Scanner ON.

---

## 🔒 الأمان (مهم)
- الداشبورد ما فيهاش Password — أي واحد عندو الـ IP يقدر يوصل ليها.
  - ما تشاركش الـ IP مع أي واحد.
  - أحسن: قفل Port 8000 غير من الـ IP ديالك:
    ```bash
    sudo ufw delete allow 8000/tcp
    sudo ufw allow from YOUR_HOME_IP to any port 8000 proto tcp
    ```
    (Telegram Signals غادي يبقاو خدامين حيت السيرفر هو اللي كيتصل، ماشي العكس)
- خلي SSH بـ Key + Password قوي.

## 🔄 ملي كتبغي تحدّث البوت
```bash
cd /opt/smc
sudo bash deploy/update.sh
```

## 🛑 إيقاف / إعادة تشغيل
```bash
sudo systemctl stop smc-terminal     # توقيف
sudo systemctl start smc-terminal    # تشغيل
sudo systemctl restart smc-terminal  # إعادة
```

## ❓ مشاكل معروفة
- **الداشبورد ما كتحلش**: تأكد من الـ Firewall ديال الشركة (Hetzner Cloud Panel → Firewall → افتح 8000)
- **Telegram ما كيوصلش**: `journalctl -u smc-terminal` — غادي يبان الخطأ. تأكد من `.env`
- **البوت وقف**: `systemctl status smc-terminal` — الخدمة كترجع بوحدها (Restart=always) إلا طاح

## 💰 التكلفة
VPS رخيص: ~€4–6/شهر. إلا بغيتي فابور: Oracle Cloud Free Tier (ARM) — التثبيت هو هو.
