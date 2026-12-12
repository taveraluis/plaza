from app.database import SessionLocal
from app.models import Business, SystemSettings
from app.seed import seed_if_empty


def test_restart_preserves_marketplace_settings_and_shops(client):
    with SessionLocal() as db:
        row = db.query(SystemSettings).one()
        row.seo_title = "Mano a Mano | Mercado local"
        row.marketplace_tagline = "Tijuana"
        db.commit()
        count = db.query(Business).count()
        seed_if_empty(db)
        assert db.query(Business).count() == count
        assert db.query(SystemSettings).one().seo_title == "Mano a Mano | Mercado local"
        assert row.marketplace_tagline == "Tijuana"
