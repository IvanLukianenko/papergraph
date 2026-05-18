from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def _uuid() -> str:
    return uuid4().hex


def _now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    # Humans authenticate with a password; agents only via API tokens, so the
    # hash is nullable.
    password_hash: Mapped[str | None] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="human")  # human | agent
    description: Mapped[str | None] = mapped_column(Text)
    # For agents: the human user who created this agent. NULL for humans.
    created_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    graphs: Mapped[list["Graph"]] = relationship(back_populates="owner", cascade="all, delete-orphan")
    api_tokens: Mapped[list["ApiToken"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        foreign_keys="ApiToken.user_id",
    )


class Graph(Base):
    __tablename__ = "graphs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    # Graph-level scratchpad: a free-form Markdown agenda for the team
    # (hypotheses, gaps, last night's digest). Edited via REST + MCP, mutations
    # broadcast through the same WebSocket layer the rest of the graph uses.
    scratchpad: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    owner: Mapped[User] = relationship(back_populates="graphs")
    papers: Mapped[list["Paper"]] = relationship(back_populates="graph", cascade="all, delete-orphan")
    edges: Mapped[list["Edge"]] = relationship(back_populates="graph", cascade="all, delete-orphan")
    share_links: Mapped[list["ShareLink"]] = relationship(back_populates="graph", cascade="all, delete-orphan")
    memberships: Mapped[list["GraphMembership"]] = relationship(
        back_populates="graph", cascade="all, delete-orphan"
    )


class GraphMembership(Base):
    __tablename__ = "graph_memberships"
    __table_args__ = (UniqueConstraint("graph_id", "user_id", name="uq_membership"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    graph_id: Mapped[str] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # owner | editor | viewer
    invited_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    graph: Mapped[Graph] = relationship(back_populates="memberships")
    user: Mapped[User] = relationship(foreign_keys=[user_id])
    invited_by: Mapped[User | None] = relationship(foreign_keys=[invited_by_id])


class Paper(Base):
    __tablename__ = "papers"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    graph_id: Mapped[str] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    authors: Mapped[list[str] | None] = mapped_column(JSON)
    year: Mapped[int | None] = mapped_column()
    venue: Mapped[str | None] = mapped_column(String(255))
    abstract: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(String(1024))
    doi: Mapped[str | None] = mapped_column(String(255))
    arxiv_id: Mapped[str | None] = mapped_column(String(64))
    semantic_scholar_id: Mapped[str | None] = mapped_column(String(64))
    tags: Mapped[list[str] | None] = mapped_column(JSON)
    notes: Mapped[str | None] = mapped_column(Text)
    # Structured agent-readable fields. Filled by humans or AI agents via the
    # paper inspector / MCP. Used by the morning-brief skill to synthesize
    # over the team's running agenda rather than raw abstracts.
    methodology_summary: Mapped[str | None] = mapped_column(Text, default=None)
    result_quotes: Mapped[list[str] | None] = mapped_column(JSON, default=None)
    # Each entry: {"hypothesis": str, "relation": "introduces|extends|refutes|tests|supports"}
    connects_to_hypotheses: Mapped[list[dict] | None] = mapped_column(JSON, default=None)
    x: Mapped[float] = mapped_column(Float, default=0.0)
    y: Mapped[float] = mapped_column(Float, default=0.0)
    color: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, index=True
    )

    graph: Mapped[Graph] = relationship(back_populates="papers")
    comments: Mapped[list["Comment"]] = relationship(
        back_populates="paper",
        cascade="all, delete-orphan",
        foreign_keys="Comment.paper_id",
    )


class Edge(Base):
    __tablename__ = "edges"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    graph_id: Mapped[str] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"), index=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"), index=True)
    target_id: Mapped[str] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32), default="related")  # cites, related, contradicts, extends, custom
    label: Mapped[str | None] = mapped_column(String(255))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    graph: Mapped[Graph] = relationship(back_populates="edges")
    comments: Mapped[list["Comment"]] = relationship(
        back_populates="edge",
        cascade="all, delete-orphan",
        foreign_keys="Comment.edge_id",
    )


class Comment(Base):
    __tablename__ = "comments"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    author_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    paper_id: Mapped[str | None] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"), index=True)
    edge_id: Mapped[str | None] = mapped_column(ForeignKey("edges.id", ondelete="CASCADE"), index=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)

    author: Mapped[User] = relationship()
    paper: Mapped[Paper | None] = relationship(back_populates="comments", foreign_keys=[paper_id])
    edge: Mapped[Edge | None] = relationship(back_populates="comments", foreign_keys=[edge_id])


class ShareLink(Base):
    __tablename__ = "share_links"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    graph_id: Mapped[str] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"), index=True)
    slug: Mapped[str] = mapped_column(String(32), unique=True, index=True, default=_uuid)
    can_comment: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    graph: Mapped[Graph] = relationship(back_populates="share_links")


class ApiToken(Base):
    """Long-lived bearer token for API / MCP access. Revocable."""

    __tablename__ = "api_tokens"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # SHA-256 hex digest of the plaintext token. Plaintext is shown to the user
    # once at creation and never stored.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    # First 8 chars of the plaintext (after the prefix) so the user can
    # recognize a token in the list without seeing the full secret.
    token_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship(back_populates="api_tokens", foreign_keys=[user_id])


Index("ix_edges_pair", Edge.source_id, Edge.target_id)
