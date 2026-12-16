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
            "topics": [], "active_topic": None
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
