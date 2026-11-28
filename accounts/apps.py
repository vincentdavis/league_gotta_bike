from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'accounts'

    def ready(self):
        # Register project-wide system checks (production SECRET_KEY guard).
        from league_gotta_bike import checks  # noqa: F401
