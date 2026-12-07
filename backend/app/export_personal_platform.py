"""Read-only local operator export for Personal Platform (no HTTP endpoint)."""
import argparse
import asyncio
import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from sqlalchemy import select, text
from app.core.database import AsyncSessionLocal, engine
from app.models import Card, CardPriceSnapshot, Collection, CollectionItem, CollectionMember, User
from app.services.card_media_service import CardMediaService

MAX_TOTAL = 1024 * 1024 * 1024
MAX_IMAGE = 5 * 1024 * 1024
MAX_PACKAGE = 1024 * 1024 * 1024
MAX_JSON = 32 * 1024 * 1024

def encode(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(type(value).__name__)

def row(obj, excluded=()):
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns if c.name not in excluded}

async def export(username, output, unowned_ids):
    output = output.resolve()
    if output.exists():
        raise ValueError("Output already exists; choose a new path.")
    media = CardMediaService()
    async with AsyncSessionLocal() as db:
        async with db.begin():
            await db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
            owner = await db.scalar(select(User.id).where(User.username == username))
            if owner is None:
                raise ValueError("User not found.")
            collections = list((await db.scalars(select(Collection).where(Collection.owner_user_id == owner).order_by(Collection.id))).all())
            if unowned_ids:
                extra = list((await db.scalars(select(Collection).where(Collection.owner_user_id.is_(None), Collection.id.in_(unowned_ids)))).all())
                if {c.id for c in extra} != set(unowned_ids):
                    raise ValueError("An explicitly selected unowned collection was not found or has an owner.")
                collections += extra
            collections.sort(key=lambda c: c.id)
            ids = [c.id for c in collections]
            items = list((await db.scalars(select(CollectionItem).where(CollectionItem.collection_id.in_(ids)).order_by(CollectionItem.id))).all())
            cards = list((await db.scalars(select(Card).where(Card.id.in_({i.card_id for i in items})).order_by(Card.id))).all())
            snapshots = list((await db.scalars(select(CardPriceSnapshot).where(CardPriceSnapshot.collection_item_id.in_([i.id for i in items])).order_by(CardPriceSnapshot.id))).all())
            members = list((await db.scalars(select(CollectionMember).where(CollectionMember.collection_id.in_(ids)).order_by(CollectionMember.id))).all())
            if len(collections)>500 or len(cards)>20000 or len(items)>20000 or len(snapshots)>200000:
                raise ValueError("Export exceeds initial PP migration limits.")
            doc = {
                "format": "pokevault-personal-platform", "version": 1,
                "exported_at": datetime.now(timezone.utc),
                "collections": [row(c, ("owner_user_id",)) | {"was_unowned": c.owner_user_id is None} for c in collections],
                "cards": [row(c, ("local_image_small_path","local_image_large_path")) for c in cards],
                "items": [row(i) for i in items],
                "snapshots": [row(s, ("raw_payload_json",)) for s in snapshots],
                "memberships": [{"collection_id": m.collection_id, "role": m.role} for m in members],
                "excluded": ["user accounts and credentials", "collaborator identities", "raw provider payloads"],
                "images": [], "warnings": []
            }
            output.parent.mkdir(parents=True, exist_ok=True)
            fd, temp = tempfile.mkstemp(dir=output.parent, prefix=".pv-export-", suffix=".tmp")
            os.close(fd)
            try:
                total = 0
                with ZipFile(temp, "w", compression=ZIP_DEFLATED, compresslevel=5) as archive:
                    for card in cards:
                        for size in ("large", "small"):
                            local = media.get_local_image_path(card, size)
                            if local is None or not local.is_file():
                                if getattr(card, f"local_image_{size}_path"):
                                    doc["warnings"].append({"card_id": card.id, "size": size, "reason": "missing_local_image"})
                                continue
                            with local.open("rb") as stream:
                                data = stream.read(MAX_IMAGE + 1)
                            if not data or len(data)>MAX_IMAGE:
                                raise ValueError(f"Image size outside allowed range: card {card.id}/{size}")
                            total += len(data)
                            if total>MAX_TOTAL:
                                raise ValueError("Export exceeds uncompressed package limit.")
                            name = f"images/{card.id}/{size}.bin"
                            archive.writestr(name, data)
                            doc["images"].append({"card_id": card.id, "size": size, "path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
                    payload = json.dumps(doc, default=encode, ensure_ascii=False, separators=(",",":"), allow_nan=False).encode("utf-8")
                    if len(payload)>MAX_JSON or total+len(payload)>MAX_TOTAL:
                        raise ValueError("Manifest exceeds migration limits.")
                    archive.writestr("manifest.json", payload)
                if Path(temp).stat().st_size>MAX_PACKAGE:
                    raise ValueError(f"Compressed package is {Path(temp).stat().st_size / (1024 * 1024):.2f} MiB; maximum is {MAX_PACKAGE / (1024 * 1024):.0f} MiB.")
                # Hard-link publication fails rather than overwrites a concurrent output.
                os.link(temp, output)
            finally:
                Path(temp).unlink(missing_ok=True)
    print(f"Exported {len(collections)} collections, {len(cards)} cards, {len(items)} items, {len(snapshots)} snapshots to {output}")

async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username", required=True, help="Export collections owned by this existing user.")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--include-unowned", nargs="*", type=int, default=[], help="Explicit IDs of unowned collections; local operator only.")
    args = parser.parse_args()
    try:
        await export(args.username, args.output, args.include_unowned)
    finally:
        await engine.dispose()

if __name__ == "__main__":
    asyncio.run(main())
