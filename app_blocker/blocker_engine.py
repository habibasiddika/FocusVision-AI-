class BlockerEngine:

    def __init__(self):

        self.user_limits = {
            "child": 30,
            "adult": 60,
            "unknown": 45
        }

    def get_limit(self, user_type):

        return self.user_limits.get(
            user_type.lower(),
            self.user_limits["unknown"]
        ) * 60

    def check_usage(self, app_name, usage_seconds, user_type):

        limit = self.get_limit(user_type)

        usage_seconds = max(0, int(usage_seconds))

        remaining = max(0, limit - usage_seconds)

        return {
            "app_name": app_name,
            "usage_seconds": usage_seconds,
            "limit_seconds": limit,
            "remaining_seconds": remaining,
            "limit_reached": usage_seconds >= limit
        }

    def get_action(self, user_type, limit_reached):

        if not limit_reached:
            return "allow"

        user_type = user_type.lower()

        if user_type == "child":
            return "block"

        elif user_type == "adult":
            return "warning"

        return "reminder"
