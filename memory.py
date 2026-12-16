import json
import os
import random
from datetime import datetime, timedelta
from upstash_redis import Redis

url = os.environ.get("UPSTASH_REDIS_REST_URL")
token = os.environ.get("UPSTASH_REDIS_REST_TOKEN")
redis = Redis(url=url, token=token) if url and token else None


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

    def get_user_data(self, user_id: int):
        defaults = {
            "history": [], "referred_by": None, "referrals": 0,
            "daily_requests": 0, "last_request_date": "",
            "premium_until": None, "last_spin_date": "",
            "xp": 0, "pic_size": "1024x1024", "pic_style": "photo",
            "bonus_requests": 0, "extra_requests": 0
        }
        if user_id not in self.memory:
            self.memory[user_id] = dict(defaults)
        u = self.memory[user_id]
        for k, v in defaults.items():
            if k not in u:
                u[k] = v
        return u

    def peek_user(self, user_id: int):
        """Возвращает данные, но НЕ создаёт пользователя."""
        return self.memory.get(user_id)

    def is_premium_peek(self, user_id: int) -> bool:
        """Проверка VIP без создания записи."""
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

    def get_history(self, user_id: int, limit: int = 5):
        return self.get_user_data(user_id).get("history", [])[-limit * 2:]

    def add_message(self, user_id: int, role: str, content: str):
        self.get_user_data(user_id)["history"].append({"role": role, "content": content})
        self.save_memory()

    def clear_history(self, user_id: int):
        self.get_user_data(user_id)["history"] = []
        self.save_memory()

    def get_user_count(self) -> int:
        return len(self.memory)

    # --- отложенная рефералка: не создаём юзера, пока он не напишет ---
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
