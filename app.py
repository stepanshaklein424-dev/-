import os
import secrets
import random
from functools import wraps

from flask import (
    Flask, render_template, request, redirect,
    url_for, flash, session, abort
)
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event


app = Flask(__name__)

app.config["SECRET_KEY"] = os.environ.get(
    "SECRET_KEY",
    secrets.token_hex(32)
)

database_url = os.environ.get("DATABASE_URL")

if database_url:
    if database_url.startswith("postgres://"):
        database_url = database_url.replace(
            "postgres://", "postgresql://", 1
        )
    app.config["SQLALCHEMY_DATABASE_URI"] = database_url
else:
    os.makedirs(app.instance_path, exist_ok=True)
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///secret_santa.db"

app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)


class Participant(db.Model):
    __tablename__ = "participants"

    id = db.Column(db.Integer, primary_key=True)

    first_name = db.Column(
        db.String(100),
        nullable=False
    )

    last_name = db.Column(
        db.String(100),
        nullable=False
    )

    wishes = db.Column(
        db.Text,
        nullable=False
    )

    gift_link = db.Column(
        db.String(1000),
        nullable=True
    )

    token = db.Column(
        db.String(100),
        unique=True,
        nullable=False
    )

    assigned_to_id = db.Column(
        db.Integer,
        db.ForeignKey("participants.id"),
        nullable=True
    )

    viewed = db.Column(
        db.Boolean,
        default=False,
        nullable=False
    )

    assigned_to = db.relationship(
        "Participant",
        remote_side=[id],
        foreign_keys=[assigned_to_id],
        uselist=False
    )

    def __repr__(self):
        return f"<Participant {self.first_name} {self.last_name}>"


def admin_required(func):
    @wraps(func)
    def decorated_function(*args, **kwargs):
        if not session.get("admin_logged_in"):
            flash("Сначала войдите в панель администратора.", "warning")
            return redirect(url_for("admin_login"))

        return func(*args, **kwargs)

    return decorated_function


def draw_has_happened():
    participants = Participant.query.all()

    if not participants:
        return False

    return all(
        participant.assigned_to_id is not None
        for participant in participants
    )


@app.route("/", methods=["GET", "POST"])
def index():

    if request.method == "POST":

        if draw_has_happened():
            flash(
                "Жеребьёвка уже проведена. Регистрация закрыта.",
                "warning"
            )
            return redirect(url_for("index"))

        first_name = request.form.get(
            "first_name", ""
        ).strip()

        last_name = request.form.get(
            "last_name", ""
        ).strip()

        wishes = request.form.get(
            "wishes", ""
        ).strip()

        gift_link = request.form.get(
            "gift_link", ""
        ).strip()

        if not first_name or not last_name or not wishes:
            flash(
                "Заполните имя, фамилию и пожелания.",
                "danger"
            )
            return redirect(url_for("index"))

        if len(first_name) > 100 or len(last_name) > 100:
            flash(
                "Имя и фамилия не должны превышать 100 символов.",
                "danger"
            )
            return redirect(url_for("index"))

        if len(wishes) > 3000:
            flash(
                "Пожелания слишком длинные. Максимум 3000 символов.",
                "danger"
            )
            return redirect(url_for("index"))

        if len(gift_link) > 1000:
            flash(
                "Ссылка слишком длинная.",
                "danger"
            )
            return redirect(url_for("index"))

        if gift_link and not (
            gift_link.startswith("https://")
            or gift_link.startswith("http://")
        ):
            flash(
                "Ссылка должна начинаться с http:// или https://.",
                "danger"
            )
            return redirect(url_for("index"))

        participant = Participant(
            first_name=first_name,
            last_name=last_name,
            wishes=wishes,
            gift_link=gift_link or None,
            token=secrets.token_urlsafe(24)
        )

        db.session.add(participant)

        try:
            db.session.commit()
            flash(
                "Вы успешно зарегистрировались! 🎅",
                "success"
            )
        except Exception:
            db.session.rollback()
            flash(
                "Не удалось сохранить регистрацию. Попробуйте ещё раз.",
                "danger"
            )

        return redirect(url_for("index"))

    participants = Participant.query.order_by(
        Participant.id.asc()
    ).all()

    return render_template(
        "index.html",
        participants=participants,
        draw_completed=draw_has_happened()
    )


@app.route("/result/<token>")
def result(token):

    participant = Participant.query.filter_by(
        token=token
    ).first()

    if participant is None:
        abort(404)

    if participant.assigned_to_id is None:
        return render_template(
            "result.html",
            participant=None,
            draw_completed=False
        )

    participant.viewed = True
    db.session.commit()

    assigned = Participant.query.get(
        participant.assigned_to_id
    )

    return render_template(
        "result.html",
        participant=assigned,
        draw_completed=True
    )


@app.route("/admin", methods=["GET", "POST"])
def admin_login():

    if session.get("admin_logged_in"):
        return redirect(url_for("admin_panel"))

    if request.method == "POST":

        password = request.form.get("password", "")

        admin_password = os.environ.get(
            "ADMIN_PASSWORD",
            "42.03.2011.AMAMam"
        )

        if secrets.compare_digest(password, admin_password):
            session["admin_logged_in"] = True

            flash(
                "Добро пожаловать в панель администратора!",
                "success"
            )

            return redirect(url_for("admin_panel"))

        flash(
            "Неверный пароль.",
            "danger"
        )

    return render_template("login.html")


@app.route("/admin/panel")
@admin_required
def admin_panel():

    participants = Participant.query.order_by(
        Participant.id.asc()
    ).all()

    return render_template(
        "admin.html",
        participants=participants,
        draw_completed=draw_has_happened()
    )


@app.route("/admin/draw", methods=["POST"])
@admin_required
def admin_draw():

    participants = Participant.query.order_by(
        Participant.id.asc()
    ).all()

    if draw_has_happened():
        flash(
            "Жеребьёвка уже была проведена.",
            "warning"
        )
        return redirect(url_for("admin_panel"))

    if len(participants) < 2:
        flash(
            "Для проведения жеребьёвки необходимо минимум 2 участника.",
            "danger"
        )
        return redirect(url_for("admin_panel"))

    shuffled = participants.copy()

    random.SystemRandom().shuffle(shuffled)

    assignments = {}

    for index, participant in enumerate(shuffled):
        next_participant = shuffled[
            (index + 1) % len(shuffled)
        ]

        assignments[participant.id] = next_participant.id

    try:
        for participant in participants:
            participant.assigned_to_id = assignments[
                participant.id
            ]

            participant.viewed = False

        db.session.commit()

        flash(
            "🎄 Жеребьёвка успешно проведена! Все участники получили подопечных.",
            "success"
        )

    except Exception:
        db.session.rollback()

        flash(
            "Ошибка при проведении жеребьёвки.",
            "danger"
        )

    return redirect(url_for("admin_panel"))


@app.route("/admin/links")
@admin_required
def admin_links():

    participants = Participant.query.order_by(
        Participant.id.asc()
    ).all()

    return render_template(
        "admin_links.html",
        participants=participants
    )


@app.route("/admin/logout")
def admin_logout():

    session.pop("admin_logged_in", None)

    flash(
        "Вы вышли из панели администратора.",
        "info"
    )

    return redirect(url_for("admin_login"))


@app.errorhandler(404)
def page_not_found(error):
    return render_template(
        "result.html",
        participant=None,
        draw_completed=False,
        not_found=True
    ), 404


@app.errorhandler(500)
def internal_error(error):
    db.session.rollback()

    return (
        "Внутренняя ошибка сервера. Попробуйте позже.",
        500
    )


with app.app_context():
    db.create_all()


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
        debug=False
    )
