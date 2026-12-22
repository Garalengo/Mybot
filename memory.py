import json
import os
import random
import re
import time
from datetime import datetime, timedelta
from upstash_redis import Redis

url = os.environ.get("UPSTASH_REDIS_REST_URL")
token = os.environ.get("UPSTASH_REDIS_REST_TOKEN")
redis = Redis(url=url, token=token) if url and token else None

MAX_TOPICS = 5
MAX_TOPIC_MESSAGES = 16
MAX_MSG_LEN = 600


class MemoryManager:
    def __init__(self):
        self.redis = redis
        self.memory = self.load_memory()

    def load_memory(self):
        if not self.redis:
            return {}
        try:
            data = self.redis.get("bot_memory")
            if data:
                return {int(k): v for k, v in json.loads(data).items()}
        except Exception:
            pass
        return {}

    def save_memory(self):
        if not self.redis:
            return
        try:
            self.redis.set("bot_memory", json.dumps(self.memory, ensure_ascii=False))
        except Exception:
            pass

    def _now(self):
        return datetime.now().strftime("%Y-%m-%d %H:%M")

    def get_user_data(self, user_id: int):
        defaults = {
            "history": [], "referred_by": None, "referrals": 0,
            "daily_requests": 0, "last_request_date": "",
            "premium_until": None, "last_spin_date": "",
            "xp": 0, "pic_size": "1024x1024", "pic_style": "photo",
            "bonus_requests": 0, "extra_requests": 0,
            "topics": [], "active_topic": None,
            "achievements": [], "streak": 0, "last_streak_date": "",
            "my_images": [], "name": ""
        }
        if user_id not in self.memory:
            self.memory[user_id] = dict(defaults)
        u = self.memory[user_id]
        for k, v in defaults.items():
            if k not in u:
                u[k] = v
        self._migrate_old_history(u)
        return u

    def peek_user(self, user_id: int):
        return self.memory.get(user_id)

    def _migrate_old_history(self, u):
        old = u.get("history") or []
        if old and not u.get("topics"):
            msgs = [
                {"role": m.get("role", "user"),
                 "content": (m.get("content") or "")[:MAX_MSG_LEN]}
                for m in old[-MAX_TOPIC_MESSAGES:]
            ]
            u["topics"] = [{
                "id": "old",
                "title": "Прошлый диалог",
                "created": self._now(),
                "updated": self._now(),
                "messages": msgs
            }]
            u["active_topic"] = "old"
            u["history"] = []

    def _clean_title(self, text):
        t = re.sub(r"\s+", " ", (text or "")).strip()
        if not t:
            return "Диалог"
        return (t[:36] + "…") if len(t) > 38 else t

    def _find_topic(self, u, tid):
        for t in u.get("topics", []):
            if t.get("id") == tid:
                return t
        return None

    def _active_topic_obj(self, u):
        tid = u.get("active_topic")
        if tid:
            t = self._find_topic(u, tid)
            if t:
                return t
        return None

    # ---------- темы ----------
    def get_topics(self, user_id: int):
        u = self.peek_user(user_id)
        if not u:
            return []
        self._migrate_old_history(u)
        res = []
        for t in u.get("topics", []):
            res.append({
                "id": t["id"],
                "title": t.get("title", "Диалог"),
                "count": len(t.get("messages", [])),
                "updated": t.get("updated", ""),
                "active": t["id"] == u.get("active_topic")
            })
        res.sort(key=lambda x: x.get("updated", ""), reverse=True)
        return res

    def create_topic(self, user_id: int, title=None):
        u = self.get_user_data(user_id)
        tid = f"t{int(time.time() * 1000)}"
        t = {
            "id": tid,
            "title": title or "Новая тема",
            "created": self._now(),
            "updated": self._now(),
            "messages": []
        }
        u.setdefault("topics", []).append(t)
        limit = MAX_TOPICS * 2 if self.is_premium(user_id) else MAX_TOPICS
        if len(u["topics"]) > limit:
            for cand in sorted(u["topics"], key=lambda x: x.get("updated", "")):
                if cand["id"] != tid:
                    u["topics"].remove(cand)
                    break
        u["active_topic"] = tid
        self.save_memory()
        return tid

    def set_active_topic(self, user_id: int, tid: str) -> bool:
        u = self.get_user_data(user_id)
        if self._find_topic(u, tid):
            u["active_topic"] = tid
            self.save_memory()
            return True
        return False

    def ensure_active_topic(self, user_id: int, first_text=None):
        u = self.get_user_data(user_id)
        t = self._active_topic_obj(u)
        if t:
            return t["id"]
        return self.create_topic(user_id, title=(self._clean_title(first_text) if first_text else None))

    def get_topic_history(self, user_id: int, limit: int = 6):
        u = self.get_user_data(user_id)
        t = self._active_topic_obj(u)
        if not t:
            return []
        msgs = t.get("messages", [])[-limit * 2:]
        return [{"role": m["role"], "content": m["content"]} for m in msgs]

    def add_topic_message(self, user_id: int, role: str, content: str):
        u = self.get_user_data(user_id)
        t = self._active_topic_obj(u)
        if not t:
            self.ensure_active_topic(user_id, first_text=content if role == "user" else None)
            t = self._active_topic_obj(u)
        content = (content or "")[:MAX_MSG_LEN]
        if role == "user" and t.get("title") in ("Новая тема", "Диалог") and not t.get("messages"):
            t["title"] = self._clean_title(content)
        t.setdefault("messages", []).append({"role": role, "content": content})
        t["updated"] = self._now()
        self.save_memory()

    def clear_active_topic(self, user_id: int) -> bool:
        u = self.get_user_data(user_id)
        t = self._active_topic_obj(u)
        if t:
            t["messages"] = []
            t["updated"] = self._now()
            self.save_memory()
            return True
        return False

    def get_history(self, user_id: int, limit: int = 5):
        return self.get_topic_history(user_id, limit)

    def clear_history(self, user_id: int):
        u = self.get_user_data(user_id)
        self._migrate_old_history(u)
        self.clear_active_topic(user_id)

    # ---------- лимиты / VIP ----------
    def is_premium_peek(self, user_id: int) -> bool:
        u = self.memory.get(user_id)
        if not u:
            return False
        p = u.get("premium_until")
        if not p:
            return False
        try:
            return datetime.now() < datetime.strptime(p, "%Y-%m-%d %H:%M:%S")
        except Exception:
            return False

    def is_premium(self, user_id: int) -> bool:
        u = self.get_user_data(user_id)
        p = u.get("premium_until")
        if not p:
            return False
        try:
            return datetime.now() < datetime.strptime(p, "%Y-%m-%d %H:%M:%S")
        except Exception:
            return False

    def _reset_daily_if_needed(self, u: dict):
        today = datetime.now().strftime("%Y-%m-%d")
        if u.get("last_request_date") != today:
            u["last_request_date"] = today
            u["daily_requests"] = 0
            u["bonus_requests"] = 0

    def check_and_increment_limit(self, user_id: int, limit: int = 10, amount: int = 1) -> bool:
        _dl = self.get_setting("default_limit")
        if _dl:
            try: limit = int(_dl)
            except Exception: pass
        u = self.get_user_data(user_id)
        self._reset_daily_if_needed(u)
        level_bonus = max(0, (u.get("xp", 0) // 10))
        base = limit + level_bonus + (u.get("referrals", 0) * 5) + u.get("bonus_requests", 0)
        is_vip = self.is_premium(user_id)
        total_limit = base * 2 if is_vip else base

        has_daily_room = (u["daily_requests"] + amount <= total_limit)
        has_extra = (u.get("extra_requests", 0) >= amount)
        if not has_daily_room and not has_extra:
            return False

        if is_vip and random.random() < 0.3:
            return True

        if has_daily_room:
            u["daily_requests"] += amount
            self.save_memory()
            return True
        u["extra_requests"] -= amount
        self.save_memory()
        return True

    def get_requests_left(self, user_id: int):
        u = self.get_user_data(user_id)
        self._reset_daily_if_needed(u)
        level_bonus = max(0, (u.get("xp", 0) // 10))
        base = 10 + level_bonus + (u.get("referrals", 0) * 5) + u.get("bonus_requests", 0)
        total_daily = base * 2 if self.is_premium(user_id) else base
        left_daily = max(0, total_daily - u.get("daily_requests", 0))
        extra = u.get("extra_requests", 0)
        return left_daily, extra, left_daily + extra

    def spin_wheel(self, user_id: int) -> int:
        u = self.get_user_data(user_id)
        today = datetime.now().strftime("%Y-%m-%d")
        if u.get("last_spin_date") == today:
            return -1
        self._reset_daily_if_needed(u)
        bonus = random.randint(1, 10)
        u["last_spin_date"] = today
        u["bonus_requests"] = u.get("bonus_requests", 0) + bonus
        self.save_memory()
        return bonus

    def add_referral(self, referrer_id: int, new_user_id: int) -> bool:
        new_user = self.get_user_data(new_user_id)
        if new_user.get("referred_by"):
            return False
        self.get_user_data(referrer_id)["referrals"] += 1
        new_user["referred_by"] = referrer_id
        self.save_memory()
        return True

    def set_premium(self, user_id: int, days: int):
        u = self.get_user_data(user_id)
        now = datetime.now()
        if u.get("premium_until") and datetime.strptime(u["premium_until"], "%Y-%m-%d %H:%M:%S") > now:
            end = datetime.strptime(u["premium_until"], "%Y-%m-%d %H:%M:%S") + timedelta(days=days)
        else:
            end = now + timedelta(days=days)
        u["premium_until"] = end.strftime("%Y-%m-%d %H:%M:%S")
        self.save_memory()
        try: self.inc_vip_grants()
        except Exception: pass

    def add_extra_requests(self, user_id: int, amount: int) -> int:
        u = self.get_user_data(user_id)
        u["extra_requests"] = u.get("extra_requests", 0) + amount
        self.save_memory()
        return u["extra_requests"]

    def maybe_add_xp(self, user_id: int) -> int:
        if random.random() < 0.25:
            u = self.get_user_data(user_id)
            gain = 2 if self.is_premium(user_id) else 1
            u["xp"] = u.get("xp", 0) + gain
            self.save_memory()
            return gain
        return 0

    # ---------- админ: темы других пользователей ----------
    def admin_get_topics(self, user_id: int):
        u = self.memory.get(user_id)
        if not u:
            return []
        self._migrate_old_history(u)
        res = []
        for t in u.get("topics", []):
            res.append({
                "id": t["id"],
                "title": t.get("title", "Диалог"),
                "count": len(t.get("messages", [])),
                "updated": t.get("updated", ""),
                "active": t["id"] == u.get("active_topic")
            })
        res.sort(key=lambda x: x.get("updated", ""), reverse=True)
        return res

    def admin_get_topic(self, user_id: int, topic_id: str):
        u = self.memory.get(user_id)
        if not u:
            return None
        return self._find_topic(u, topic_id)

    def admin_get_topic_messages(self, user_id: int, topic_id: str, limit: int = 30):
        u = self.memory.get(user_id)
        if not u:
            return []
        t = self._find_topic(u, topic_id)
        if not t:
            return []
        msgs = t.get("messages", [])[-limit:]
        return [{"role": m.get("role"), "content": m.get("content"), "admin": m.get("admin", False)} for m in msgs]

    def admin_add_message(self, user_id: int, topic_id: str, role: str, content: str, by_admin: bool = False) -> bool:
        u = self.get_user_data(user_id)
        t = self._find_topic(u, topic_id)
        if not t:
            return False
        content = (content or "")[:MAX_MSG_LEN]
        msg = {"role": role, "content": content}
        if by_admin:
            msg["admin"] = True
        t.setdefault("messages", []).append(msg)
        t["updated"] = self._now()
        self.save_memory()
        return True

    def delete_topic(self, user_id: int, topic_id: str) -> bool:
        u = self.get_user_data(user_id)
        topics = u.get("topics", [])
        before = len(topics)
        topics = [t for t in topics if t.get("id") != topic_id]
        if len(topics) == before:
            return False
        u["topics"] = topics
        if u.get("active_topic") == topic_id:
            if topics:
                topics.sort(key=lambda x: x.get("updated", ""), reverse=True)
                u["active_topic"] = topics[0]["id"]
            else:
                u["active_topic"] = None
        self.save_memory()
        return True


    # ---------- НАСТРОЙКИ ----------
    def get_settings(self) -> dict:
        if not self.redis: return {}
        try: return json.loads(self.redis.get("bot_settings") or "{}")
        except Exception: return {}

    def save_settings(self, s: dict):
        if not self.redis: return
        try: self.redis.set("bot_settings", json.dumps(s, ensure_ascii=False))
        except Exception: pass

    def get_setting(self, key, default=None):
        return self.get_settings().get(key, default)

    def set_setting(self, key, value):
        s = self.get_settings(); s[key] = value; self.save_settings(s)

    # ---------- ПРОМОКОДЫ ----------
    def get_promos(self) -> dict:
        if not self.redis: return {}
        try: return json.loads(self.redis.get("bot_promos") or "{}")
        except Exception: return {}

    def save_promos(self, p: dict):
        if not self.redis: return
        try: self.redis.set("bot_promos", json.dumps(p, ensure_ascii=False))
        except Exception: pass

    def add_promo(self, code, ptype, value, uses, channel=None):
        p = self.get_promos()
        if code in p: return False
        p[code] = {"type": ptype, "value": value, "uses_left": uses, "total_uses": uses, "used_by": [], "channel": channel or ""}
        self.save_promos(p); return True

    def delete_promo(self, code):
        p = self.get_promos()
        if code in p:
            del p[code]; self.save_promos(p); return True
        return False

    def use_promo(self, user_id, code):
        p = self.get_promos()
        if code not in p: return None, "Код не найден"
        it = p[code]
        if it["uses_left"] <= 0: return None, "Код использован"
        if user_id in it.get("used_by", []): return None, "Ты уже использовал этот код"
        it["uses_left"] -= 1
        it.setdefault("used_by", []).append(user_id)
        p[code] = it; self.save_promos(p)
        if it["type"] == "vip":
            self.set_premium(user_id, it["value"])
            return it, f"VIP на {it['value']} дн. активирован!"
        if it["type"] == "req":
            self.add_extra_requests(user_id, it["value"])
            return it, f"+{it['value']} запросов начислено!"
        return None, "Ошибка"

    # ---------- БАН / МУТ / РОЛИ ----------
    def ban_user(self, uid, reason=""):
        u = self.get_user_data(uid); u["banned"] = True; u["ban_reason"] = reason; self.save_memory()

    def unban_user(self, uid):
        u = self.get_user_data(uid); u["banned"] = False; u["ban_reason"] = ""; self.save_memory()

    def is_banned(self, uid):
        u = self.memory.get(uid); return bool(u and u.get("banned"))

    def mute_user(self, uid, minutes):
        u = self.get_user_data(uid)
        u["muted_until"] = (datetime.now() + timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S")
        self.save_memory()

    def is_muted(self, uid):
        u = self.memory.get(uid)
        if not u: return False
        m = u.get("muted_until")
        if not m: return False
        try: return datetime.now() < datetime.strptime(m, "%Y-%m-%d %H:%M:%S")
        except Exception: return False

    def set_moderator(self, uid, flag=True):
        self.get_user_data(uid)["moderator"] = flag; self.save_memory()

    def is_moderator(self, uid):
        u = self.memory.get(uid); return bool(u and u.get("moderator"))

    def list_moderators(self):
        return [uid for uid, u in self.memory.items() if u.get("moderator")]

    # ---------- СБРОСЫ ----------
    def reset_limits(self, uid):
        u = self.get_user_data(uid)
        u["daily_requests"] = 0; u["bonus_requests"] = 0
        u["last_request_date"] = datetime.now().strftime("%Y-%m-%d"); self.save_memory()

    def reset_xp(self, uid):
        self.get_user_data(uid)["xp"] = 0; self.save_memory()

    def remove_vip(self, uid):
        self.get_user_data(uid)["premium_until"] = None; self.save_memory()

    def delete_user(self, uid):
        if uid in self.memory:
            del self.memory[uid]; self.save_memory(); return True
        return False

    # ---------- ЛОГ АДМИНА ----------
    def admin_log(self, text):
        if not self.redis: return
        try:
            entry = json.dumps({"ts": time.time(), "text": text}, ensure_ascii=False)
            self.redis.lpush("bot_admin_log", entry)
            self.redis.ltrim("bot_admin_log", 0, 499)
        except Exception: pass

    def get_admin_log(self, n=50):
        if not self.redis: return []
        try:
            items = self.redis.lrange("bot_admin_log", 0, n-1) or []
            out = []
            for x in items:
                try: out.append(json.loads(x if isinstance(x, str) else x.decode()))
                except Exception: pass
            return out
        except Exception: return []

    # ---------- БЭКАПЫ ----------
    def create_backup(self):
        if not self.redis: return False
        try:
            ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            self.redis.set(f"bot_backup:{ts}", json.dumps(self.memory, ensure_ascii=False), ex=86400*30)
            return ts
        except Exception: return False

    def list_backups(self):
        if not self.redis: return []
        try:
            keys = self.redis.keys("bot_backup:*") or []
            out = []
            for k in keys:
                s = k.decode() if isinstance(k, bytes) else str(k)
                if "bot_backup:" in s: out.append(s.replace("bot_backup:", ""))
            return sorted(out, reverse=True)
        except Exception: return []

    def restore_backup(self, ts):
        if not self.redis: return False
        try:
            data = self.redis.get(f"bot_backup:{ts}")
            if not data: return False
            self.memory = {int(k): v for k, v in json.loads(data).items()}
            self.save_memory(); return True
        except Exception: return False



    # ---------- СТОП-СЛОВА ----------
    def get_stopwords(self):
        try: return json.loads(self.redis.get("bot_stopwords") or "[]") if self.redis else []
        except Exception: return []

    def save_stopwords(self, arr):
        if self.redis:
            try: self.redis.set("bot_stopwords", json.dumps(arr, ensure_ascii=False))
            except Exception: pass

    def add_stopword(self, w):
        arr = self.get_stopwords(); w = w.strip().lower()
        if w and w not in arr: arr.append(w); self.save_stopwords(arr); return True
        return False

    def remove_stopword(self, w):
        arr = self.get_stopwords(); w = w.strip().lower()
        if w in arr: arr.remove(w); self.save_stopwords(arr); return True
        return False

    # ---------- ЖАЛОБЫ ----------
    def add_report(self, from_uid, target_uid, text):
        if not self.redis: return None
        try:
            rid = str(int(time.time()*1000))
            item = {"id": rid, "from": from_uid, "target": target_uid, "text": text, "ts": time.time()}
            self.redis.lpush("bot_reports", json.dumps(item, ensure_ascii=False))
            self.redis.ltrim("bot_reports", 0, 199)
            return rid
        except Exception: return None

    def get_reports(self, n=30):
        if not self.redis: return []
        try:
            items = self.redis.lrange("bot_reports", 0, n-1) or []
            return [json.loads(x if isinstance(x,str) else x.decode()) for x in items]
        except Exception: return []

    def clear_report(self, rid):
        if not self.redis: return
        try:
            items = self.get_reports(200)
            keep = [it for it in items if it.get("id") != rid]
            self.redis.delete("bot_reports")
            for it in reversed(keep):
                self.redis.lpush("bot_reports", json.dumps(it, ensure_ascii=False))
        except Exception: pass

    # ---------- ТЕГИ ----------
    def get_tags(self, uid):
        u = self.peek_user(uid) or {}; return u.get("tags", [])

    def add_tag(self, uid, tag):
        u = self.get_user_data(uid); tags = u.setdefault("tags", [])
        tag = tag.strip().lower()
        if tag and tag not in tags: tags.append(tag); self.save_memory(); return True
        return False

    def remove_tag(self, uid, tag):
        u = self.get_user_data(uid); tags = u.get("tags", [])
        tag = tag.strip().lower()
        if tag in tags: tags.remove(tag); self.save_memory(); return True
        return False

    # ---------- ИСТОРИЯ БАНОВ ----------
    def ban_user_timed(self, uid, reason, hours=None):
        u = self.get_user_data(uid)
        u["banned"] = True; u["ban_reason"] = reason
        if hours:
            u["banned_until"] = (datetime.now() + timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
        else:
            u["banned_until"] = None
        hist = u.setdefault("ban_history", [])
        hist.append({"ts": datetime.now().strftime("%Y-%m-%d %H:%M"), "reason": reason, "hours": hours})
        if len(hist) > 20: u["ban_history"] = hist[-20:]
        self.save_memory()

    def get_ban_history(self, uid):
        u = self.peek_user(uid) or {}; return u.get("ban_history", [])

    # ---------- ЭКОНОМИКА ----------
    def get_economy(self):
        try: return json.loads(self.redis.get("bot_economy") or "{}") if self.redis else {}
        except Exception: return {}

    def set_economy(self, key, value):
        e = self.get_economy(); e[key] = value
        if self.redis:
            try: self.redis.set("bot_economy", json.dumps(e, ensure_ascii=False))
            except Exception: pass

    # ---------- ТРЕКИНГ / ОТЧЁТЫ ----------
    def track_event(self, uid, event):
        if not self.redis: return
        try:
            day = datetime.now().strftime("%Y-%m-%d")
            hour = datetime.now().strftime("%H")
            self.redis.hincrby(f"ev:{day}", event, 1)
            self.redis.hincrby("ev_hours", hour, 1)
            self.redis.sadd(f"ev_users:{event}", str(uid))
            self.redis.set(f"ev_first:{uid}", day, ex=86400*365)
            self.redis.set(f"ev_last:{uid}", day, ex=86400*365)
        except Exception: pass

    def get_funnel(self, day=None):
        day = day or datetime.now().strftime("%Y-%m-%d")
        if not self.redis: return {}
        try:
            d = self.redis.hgetall(f"ev:{day}") or {}
            out = {}
            for k,v in d.items():
                kk = k.decode() if isinstance(k,bytes) else k
                out[kk] = int(v)
            return out
        except Exception: return {}

    def get_retention(self):
        if not self.redis: return {}
        try:
            today = datetime.now().date()
            out = {"d1": 0, "d7": 0, "total": 0}
            for uid in self.memory:
                first = self.redis.get(f"ev_first:{uid}")
                last = self.redis.get(f"ev_last:{uid}")
                if not first: continue
                out["total"] += 1
                try:
                    f = datetime.strptime(first if isinstance(first,str) else first.decode(), "%Y-%m-%d").date()
                    l = datetime.strptime(last if isinstance(last,str) else last.decode(), "%Y-%m-%d").date()
                    if (l - f).days >= 1: out["d1"] += 1
                    if (l - f).days >= 7: out["d7"] += 1
                except Exception: pass
            return out
        except Exception: return {}

    def get_hourly_activity(self):
        if not self.redis: return {}
        try:
            d = self.redis.hgetall("ev_hours") or {}
            return { (k.decode() if isinstance(k,bytes) else k): int(v) for k,v in d.items() }
        except Exception: return {}

    def get_top_referrers(self, n=10):
        return sorted([(u.get("referrals",0), uid) for uid,u in self.memory.items() if u.get("referrals",0)>0], reverse=True)[:n]

    def get_vip_grants(self, day=None):
        day = day or datetime.now().strftime("%Y-%m-%d")
        if not self.redis: return 0
        try:
            v = self.redis.get(f"vip_grants:{day}")
            return int(v or 0)
        except Exception: return 0

    def inc_vip_grants(self, n=1):
        if not self.redis: return
        try:
            day = datetime.now().strftime("%Y-%m-%d")
            self.redis.incrby(f"vip_grants:{day}", n)
        except Exception: pass

    # ---------- КОНТЕНТ ----------
    def get_prompt_library(self):
        try: return json.loads(self.redis.get("bot_prompt_lib") or "[]") if self.redis else []
        except Exception: return []

    def save_prompt_library(self, arr):
        if self.redis:
            try: self.redis.set("bot_prompt_lib", json.dumps(arr, ensure_ascii=False))
            except Exception: pass

    def add_prompt_example(self, title, prompt):
        arr = self.get_prompt_library(); arr.append({"title": title, "prompt": prompt})
        if len(arr) > 30: arr = arr[-30:]
        self.save_prompt_library(arr)

    def get_daily_quote(self):
        try: return json.loads(self.redis.get("bot_daily_quote") or "{}") if self.redis else {}
        except Exception: return {}

    def set_daily_quote(self, text, hour=10):
        if self.redis:
            try: self.redis.set("bot_daily_quote", json.dumps({"text": text, "hour": hour}, ensure_ascii=False))
            except Exception: pass

    def get_banner(self):
        try: return json.loads(self.redis.get("bot_banner") or "{}") if self.redis else {}
        except Exception: return {}

    def set_banner(self, url, text):
        if self.redis:
            try: self.redis.set("bot_banner", json.dumps({"url": url, "text": text}, ensure_ascii=False))
            except Exception: pass

    def get_scheduled(self):
        try: return json.loads(self.redis.get("bot_scheduled") or "[]") if self.redis else []
        except Exception: return []

    def save_scheduled(self, arr):
        if self.redis:
            try: self.redis.set("bot_scheduled", json.dumps(arr, ensure_ascii=False))
            except Exception: pass

    def add_scheduled(self, ts, text, seg):
        arr = self.get_scheduled(); arr.append({"ts": ts, "text": text, "seg": seg}); self.save_scheduled(arr)


    # ---------- НАСТРОЙКИ ПОЛЬЗОВАТЕЛЯ ----------
    def get_user_settings(self, uid: int) -> dict:
        u = self.get_user_data(uid)
        return u.get("user_settings") or {"style": "toxic", "mat": True, "length": "short"}

    def set_user_setting(self, uid: int, key: str, value):
        u = self.get_user_data(uid)
        s = u.get("user_settings") or {"style": "toxic", "mat": True, "length": "short"}
        s[key] = value
        u["user_settings"] = s
        self.save_memory()

    # ---------- ФАКТЫ О ПОЛЬЗОВАТЕЛЕ ----------
    def get_user_facts(self, uid: int) -> list:
        u = self.get_user_data(uid)
        return u.get("facts") or []

    def add_user_fact(self, uid: int, fact: str) -> bool:
        u = self.get_user_data(uid)
        facts = u.get("facts") or []
        fact = (fact or "").strip()[:200]
        if fact and fact not in facts:
            facts.append(fact)
            if len(facts) > 10:
                facts = facts[-10:]
            u["facts"] = facts
            self.save_memory()
            return True
        return False

    # ---------- ПОСЛЕДНИЙ ОТВЕТ (для кнопок) ----------
    def set_last_response(self, uid: int, user_prompt: str, assistant_text: str):
        if not self.redis:
            return
        try:
            payload = json.dumps({"p": (user_prompt or "")[:1000], "a": (assistant_text or "")[:3000]}, ensure_ascii=False)
            self.redis.set(f"last_resp:{uid}", payload, ex=3600)
        except Exception:
            pass

    def get_last_response(self, uid: int):
        if not self.redis:
            return None
        try:
            raw = self.redis.get(f"last_resp:{uid}")
            if raw:
                return json.loads(raw if isinstance(raw, str) else raw.decode())
        except Exception:
            pass
        return None

    # ---------- КЭШ ----------
    def cache_get(self, key: str):
        if not self.redis:
            return None
        try:
            raw = self.redis.get(f"cache:{key}")
            if raw:
                return raw if isinstance(raw, str) else raw.decode()
        except Exception:
            pass
        return None

    def cache_set(self, key: str, value: str, ttl: int = 3600):
        if not self.redis:
            return
        try:
            self.redis.set(f"cache:{key}", value, ex=ttl)
        except Exception:
            pass

    # ---------- ИМЯ ----------
    def set_user_name(self, uid: int, name: str):
        u = self.get_user_data(uid)
        u["name"] = (name or "").strip()[:50]
        self.save_memory()

    def get_user_name(self, uid: int) -> str:
        return (self.get_user_data(uid).get("name") or "").strip()

    # ---------- ГАЛЕРЕЯ КАРТИНОК ----------
    def add_my_image(self, uid: int, prompt: str, url: str = ""):
        u = self.get_user_data(uid)
        imgs = u.get("my_images") or []
        imgs.append({"p": (prompt or "")[:200], "u": url, "t": int(time.time())})
        if len(imgs) > 10:
            imgs = imgs[-10:]
        u["my_images"] = imgs
        self.save_memory()

    def get_my_images(self, uid: int):
        return list(reversed(self.get_user_data(uid).get("my_images") or []))

    # ---------- СУММАРИЗАЦИЯ ТЕМЫ ----------
    def summarize_topic_if_needed(self, uid: int, threshold: int = 20, keep: int = 10):
        u = self.get_user_data(uid)
        tid = u.get("active_topic")
        if not tid:
            return None
        for t in u.get("topics", []):
            if t.get("id") == tid:
                msgs = t.get("messages") or []
                if len(msgs) >= threshold:
                    return msgs[:len(msgs) - keep]
                return None
        return None

    def apply_topic_summary(self, uid: int, summary_text: str, drop: int):
        u = self.get_user_data(uid)
        tid = u.get("active_topic")
        if not tid:
            return
        for t in u.get("topics", []):
            if t.get("id") == tid:
                msgs = t.get("messages") or []
                if len(msgs) > drop:
                    new_msgs = [{"role": "system", "content": f"[Краткое содержание прошлых сообщений]: {summary_text[:800]}"}] + msgs[drop:]
                    t["messages"] = new_msgs
                    self.save_memory()
                return

    def get_user_setting_safe(self, uid: int, key: str, default=None):
        u = self.get_user_data(uid)
        s = u.get("user_settings") or {}
        return s.get(key, default)

    def get_user_count(self) -> int:
        return len(self.memory)

    def set_pending_ref(self, user_id: int, referrer_id: int):
        if not self.redis:
            return
        try:
            self.redis.set(f"pending_ref:{user_id}", str(referrer_id), ex=86400 * 30)
        except Exception:
            pass

    def pop_pending_ref(self, user_id: int):
        if not self.redis:
            return None
        try:
            key = f"pending_ref:{user_id}"
            val = self.redis.get(key)
            if val:
                self.redis.delete(key)
                return int(val)
        except Exception:
            pass
        return None
