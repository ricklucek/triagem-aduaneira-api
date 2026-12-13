from marshmallow import Schema, ValidationError, fields, validate, validates_schema

COLUMNS = ("client", "status", "manager", "payment", "date", "services", "da", "ae", "version", "active")
CARDS = ("total", "published", "draft", "archived", "six", "year", "linked", "missing", "created", "assigned", "responsible")


def choices(values, *, required=True):
    return fields.List(
        fields.String(validate=validate.OneOf(values)),
        required=required,
        validate=validate.Length(min=1, max=len(values)),
    )


class DirectoryFilters(Schema):
    q = fields.String(validate=validate.Length(max=255))
    status = fields.String(validate=validate.OneOf(("draft", "published", "archived")))
    link = fields.String(validate=validate.OneOf(("linked", "missing")))
    age = fields.String(validate=validate.OneOf(("6", "12")))
    payment = fields.String(validate=validate.OneOf(("TRANSFERENCIA", "BOLETO", "PIX", "unknown")))
    manager = fields.UUID()
    da = fields.UUID()
    ae = fields.UUID()
    services = fields.UUID()
    active = fields.String(validate=validate.OneOf(("yes", "no")))
    mine = choices(("created", "assigned", "responsible"), required=False)
    since = fields.Date()
    until = fields.Date()

    @validates_schema
    def check_dates(self, data, **kwargs):
        if data.get("since") and data.get("until") and data["since"] > data["until"]:
            raise ValidationError("Intervalo de datas inválido.")


class SavedView(Schema):
    id = fields.String(required=True, validate=validate.Regexp(r"^[a-zA-Z0-9_-]{1,64}$"))
    name = fields.String(required=True, validate=validate.Length(min=1, max=70))
    filters = fields.Nested(DirectoryFilters, required=True)
    columns = choices(COLUMNS)
    sort = fields.String(required=True, validate=validate.OneOf(COLUMNS))
    direction = fields.String(required=True, validate=validate.OneOf(("asc", "desc")))


class Preferences(Schema):
    revision = fields.Integer(required=True, strict=True, validate=validate.Range(min=0))
    columns = choices(COLUMNS)
    cards = choices(CARDS)
    compact = fields.Boolean(required=True)
    defaultId = fields.String(required=True, validate=validate.Length(max=64))
    views = fields.List(fields.Nested(SavedView), required=True, validate=validate.Length(max=50))

    @validates_schema
    def check_references(self, data, **kwargs):
        views = data["views"]
        ids = {v["id"] for v in views}
        names = {v["name"].strip().casefold() for v in views}
        if "" in names or len(ids) != len(views) or len(names) != len(views):
            raise ValidationError("Cada visão deve possuir um nome e um identificador únicos.")
        if data["defaultId"] and data["defaultId"] not in ids:
            raise ValidationError("Visão inicial inválida.")
        for columns in [data["columns"], *(v["columns"] for v in views)]:
            if columns[0] != "client" or len(columns) != len(set(columns)):
                raise ValidationError("Colunas inválidas.")
        if len(data["cards"]) != len(set(data["cards"])):
            raise ValidationError("Indicadores repetidos.")
