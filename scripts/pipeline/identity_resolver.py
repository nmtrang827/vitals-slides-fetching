"""Identity Resolver for Google Slides Integration.

Bridges identities between official Google APIs (Drive Activity API, Drive Revisions API,
Drive Permissions, Directory API) and Google's internal Slides changelog userMap.
"""

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set


@dataclass
class ContributorProfile:
    canonical_id: str
    display_name: str
    google_person_id: Optional[str] = None
    changelog_user_id: Optional[str] = None
    email: Optional[str] = None
    role: Optional[str] = None
    permission_id: Optional[str] = None
    photo_url: Optional[str] = None
    is_current_user: bool = False
    is_anonymous: bool = False
    identity_status: str = "unresolved"  # "resolved", "partially_resolved", "unresolved"
    source_attribution: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _safe_load_json(path_or_str: Optional[Any], warnings: List[str]) -> Optional[Any]:
    """Safely loads a JSON file with checks for missing, empty, or malformed data."""
    if not path_or_str:
        return None
    if isinstance(path_or_str, (list, dict)):
        return path_or_str
    path = Path(path_or_str)
    if not path.exists():
        return None
    try:
        if path.stat().st_size == 0:
            warnings.append(f"Skipped empty file (0 bytes): {path}")
            return None
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as err:
        warnings.append(f"Skipped malformed JSON in {path}: {err}")
        return None
    except Exception as err:
        warnings.append(f"Error reading {path}: {err}")
        return None


class IdentityResolver:
    """Resolves and unifies contributor identities across data sources."""

    def __init__(self):
        self.profiles_by_canonical: Dict[str, ContributorProfile] = {}
        self._by_person_id: Dict[str, str] = {}  # "people/123..." -> canonical_id
        self._by_hovercard_id: Dict[str, str] = {}  # "123..." -> canonical_id
        self._by_changelog_id: Dict[str, str] = {}  # "1636092..." -> canonical_id
        self._by_name: Dict[str, str] = {}  # "keshat mehra" -> canonical_id
        self._by_permission_id: Dict[str, str] = {}  # permissionId -> canonical_id
        self.source_warnings: List[str] = []

    def load_official_metadata(
        self,
        contributors_path: Optional[Any] = None,
        actor_profiles_path: Optional[Any] = None,
        permissions_path: Optional[Any] = None,
        revisions_path: Optional[Any] = None,
    ):
        """Loads and registers official API contributor identities."""
        # 1. Directory Actor Profiles
        actor_data = _safe_load_json(actor_profiles_path, self.source_warnings)
        if isinstance(actor_data, list):
            for p in actor_data:
                res = p.get("person_resource")
                name = p.get("display_name")
                if res and name:
                    self._register_or_update(
                        person_id=res,
                        display_name=name,
                        status="resolved" if p.get("status") == "resolved" else "partially_resolved",
                        source="actor_profiles",
                    )

        # 2. Permissions Records
        perm_data = _safe_load_json(permissions_path, self.source_warnings)
        if perm_data:
            perms = perm_data if isinstance(perm_data, list) else perm_data.get("permissions", [])
            for p in perms:
                perm_id = p.get("id")
                name = p.get("displayName")
                email = p.get("emailAddress")
                role = p.get("role")
                if name:
                    self._register_or_update(
                        display_name=name,
                        email=email,
                        role=role,
                        permission_id=perm_id,
                        status="partially_resolved",
                        source="permissions",
                    )

        # 3. Drive Revisions (has lastModifyingUser)
        rev_data = _safe_load_json(revisions_path, self.source_warnings)
        if rev_data:
            revs = rev_data if isinstance(rev_data, list) else rev_data.get("revisions", [])
            for r in revs:
                user = r.get("lastModifyingUser", {})
                name = user.get("displayName")
                email = user.get("emailAddress")
                perm_id = user.get("permissionId")
                if name:
                    self._register_or_update(
                        display_name=name,
                        email=email,
                        permission_id=perm_id,
                        status="partially_resolved",
                        source="revisions",
                    )

        # 4. Activity Contributors
        contrib_data = _safe_load_json(contributors_path, self.source_warnings)
        if isinstance(contrib_data, list):
            for c in contrib_data:
                actor_id = c.get("actor_id")
                name = c.get("display_name")
                status = c.get("identity_status", "unresolved")
                if actor_id:
                    self._register_or_update(
                        person_id=actor_id,
                        display_name=name,
                        status=status,
                        source="contributors",
                    )

    def load_changelog_usermap(self, user_map: Dict[str, Any]):
        """Loads and integrates the internal changelog userMap."""
        if not isinstance(user_map, dict):
            return
        for uid, info in user_map.items():
            if not isinstance(info, dict):
                continue
            name = info.get("name")
            hovercard = info.get("peopleHovercardId")
            photo = info.get("photo")
            is_anon = bool(info.get("anonymous"))

            person_id = f"people/{hovercard}" if hovercard else None

            self._register_or_update(
                changelog_id=str(uid),
                person_id=person_id,
                display_name="Anonymous" if is_anon else (name or f"User {uid}"),
                photo_url=photo,
                is_anonymous=is_anon,
                status="resolved" if (person_id or (name and not is_anon)) else "partially_resolved",
                source="changelog_usermap",
            )

    def _register_or_update(
        self,
        person_id: Optional[str] = None,
        changelog_id: Optional[str] = None,
        display_name: Optional[str] = None,
        email: Optional[str] = None,
        role: Optional[str] = None,
        permission_id: Optional[str] = None,
        photo_url: Optional[str] = None,
        is_anonymous: bool = False,
        status: str = "unresolved",
        source: str = "unknown",
    ) -> ContributorProfile:
        # Determine existing canonical_id if any
        canonical_id = None
        if person_id and person_id in self._by_person_id:
            canonical_id = self._by_person_id[person_id]
        elif changelog_id and changelog_id in self._by_changelog_id:
            canonical_id = self._by_changelog_id[changelog_id]
        elif permission_id and permission_id in self._by_permission_id:
            canonical_id = self._by_permission_id[permission_id]
        elif display_name and display_name.lower().strip() in self._by_name:
            canonical_id = self._by_name[display_name.lower().strip()]

        if canonical_id and canonical_id in self.profiles_by_canonical:
            profile = self.profiles_by_canonical[canonical_id]
            # Upgrade canonical_id to Google person_id if we previously only had an author: or changelog: fallback
            if person_id and not profile.canonical_id.startswith("people/"):
                old_canonical = profile.canonical_id
                del self.profiles_by_canonical[old_canonical]
                canonical_id = person_id
                profile.canonical_id = person_id
                self.profiles_by_canonical[canonical_id] = profile
                if profile.display_name:
                    self._by_name[profile.display_name.lower().strip()] = canonical_id
                if profile.changelog_user_id:
                    self._by_changelog_id[profile.changelog_user_id] = canonical_id
                if profile.permission_id:
                    self._by_permission_id[profile.permission_id] = canonical_id
        else:
            canonical_id = person_id or (f"changelog:{changelog_id}" if changelog_id else f"author:{display_name or 'unknown'}")
            profile = ContributorProfile(
                canonical_id=canonical_id,
                display_name=display_name or "Unknown contributor",
                google_person_id=person_id,
                changelog_user_id=changelog_id,
                email=email,
                role=role,
                permission_id=permission_id,
                photo_url=photo_url,
                is_anonymous=is_anonymous,
                identity_status=status,
            )
            self.profiles_by_canonical[canonical_id] = profile

        # Update attributes if provided
        if person_id:
            profile.google_person_id = person_id
            self._by_person_id[person_id] = canonical_id
            hover = person_id.split("/")[-1]
            self._by_hovercard_id[hover] = canonical_id
        if changelog_id:
            profile.changelog_user_id = changelog_id
            self._by_changelog_id[changelog_id] = canonical_id
        if permission_id:
            profile.permission_id = permission_id
            self._by_permission_id[permission_id] = canonical_id
        if email and not profile.email:
            profile.email = email
        if role and not profile.role:
            profile.role = role
        if photo_url and not profile.photo_url:
            profile.photo_url = photo_url
        if is_anonymous:
            profile.is_anonymous = True

        if display_name and (profile.display_name in ("Unknown contributor", None) or profile.identity_status == "unresolved"):
            profile.display_name = display_name

        if display_name:
            self._by_name[display_name.lower().strip()] = canonical_id

        if status == "resolved" or (profile.google_person_id and profile.display_name and profile.display_name != "Unknown contributor"):
            profile.identity_status = "resolved"

        if source not in profile.source_attribution:
            profile.source_attribution.append(source)

        return profile

    def resolve_author(self, author_identifier: Any) -> ContributorProfile:
        """Resolves an author string, numeric ID, or person resource to a ContributorProfile."""
        if not author_identifier:
            return self._get_unresolved("unknown")

        ident = str(author_identifier).strip()

        # 1. Match by google person ID: "people/1103..."
        if ident in self._by_person_id:
            return self.profiles_by_canonical[self._by_person_id[ident]]

        # 2. Match by raw hovercard / numeric Google ID: "1103..."
        if ident in self._by_hovercard_id:
            return self.profiles_by_canonical[self._by_hovercard_id[ident]]

        # 3. Match by changelog internal user ID
        if ident in self._by_changelog_id:
            return self.profiles_by_canonical[self._by_changelog_id[ident]]

        # 4. Match by permission ID
        if ident in self._by_permission_id:
            return self.profiles_by_canonical[self._by_permission_id[ident]]

        # 5. Match by display name (case-insensitive)
        name_key = ident.lower().strip()
        if name_key in self._by_name:
            return self.profiles_by_canonical[self._by_name[name_key]]

        # If unresolved, create a tracked unresolved profile
        return self._get_unresolved(ident)

    def _get_unresolved(self, ident: str) -> ContributorProfile:
        canonical_id = f"unresolved:{ident}"
        if canonical_id in self.profiles_by_canonical:
            return self.profiles_by_canonical[canonical_id]

        profile = ContributorProfile(
            canonical_id=canonical_id,
            display_name=ident,
            identity_status="unresolved",
            source_attribution=["unresolved_fallback"],
        )
        self.profiles_by_canonical[canonical_id] = profile
        return profile

    def get_all_profiles(self) -> List[ContributorProfile]:
        return sorted(self.profiles_by_canonical.values(), key=lambda p: (p.identity_status != "resolved", p.display_name))
