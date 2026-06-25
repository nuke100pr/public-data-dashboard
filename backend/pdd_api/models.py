"""ORM models for application (CRUD) tables. Analytical reads use explicit SQL (ADR-008).

Tables are created by the SQL migrations; these classes map onto them (no ORM-driven DDL).
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import ForeignKey, LargeBinary, MetaData, String
from sqlalchemy.dialects.postgresql import ARRAY, CITEXT, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    metadata = MetaData(schema="pdd")


class User(Base):
    __tablename__ = "users"
    user_id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(CITEXT, unique=True)
    password_hash: Mapped[str]
    display_name: Mapped[str | None]
    role: Mapped[str] = mapped_column(default="user")
    is_active: Mapped[bool] = mapped_column(default=True)
    preferences: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(server_default="now()")
    last_login_at: Mapped[datetime | None]
    deleted_at: Mapped[datetime | None]
    dashboards: Mapped[list[SavedDashboard]] = relationship(back_populates="owner", cascade="all, delete-orphan")


class UserSession(Base):
    __tablename__ = "user_sessions"
    session_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("pdd.users.user_id", ondelete="CASCADE"))
    refresh_token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default="now()")
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]


class SavedDashboard(Base):
    __tablename__ = "saved_dashboards"
    dashboard_id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("pdd.users.user_id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None]
    layout: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    is_favourite: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(server_default="now()")
    updated_at: Mapped[datetime] = mapped_column(server_default="now()")
    owner: Mapped[User] = relationship(back_populates="dashboards")
    filters: Mapped[list[DashboardFilter]] = relationship(back_populates="dashboard", cascade="all, delete-orphan",
                                                          order_by="DashboardFilter.position")


class DashboardFilter(Base):
    __tablename__ = "dashboard_filters"
    dashboard_filter_id: Mapped[int] = mapped_column(primary_key=True)
    dashboard_id: Mapped[int] = mapped_column(ForeignKey("pdd.saved_dashboards.dashboard_id", ondelete="CASCADE"))
    filter_type: Mapped[str]
    commodity_id: Mapped[int | None]
    state_id: Mapped[int | None]
    district_id: Mapped[int | None]
    market_id: Mapped[int | None]
    variety_id: Mapped[int | None]
    date_from: Mapped[date | None]
    date_to: Mapped[date | None]
    value_text: Mapped[str | None]
    position: Mapped[int] = mapped_column(default=0)
    dashboard: Mapped[SavedDashboard] = relationship(back_populates="filters")


class ExportJob(Base):
    __tablename__ = "export_jobs"
    export_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("pdd.users.user_id", ondelete="SET NULL"))
    requester_ip_hash: Mapped[bytes | None] = mapped_column(LargeBinary)
    format: Mapped[str]
    filters: Mapped[dict[str, Any]] = mapped_column(JSONB)
    dataset_version_id: Mapped[int | None]
    status: Mapped[str] = mapped_column(default="queued")
    row_count: Mapped[int | None]
    byte_size: Mapped[int | None]
    object_uri: Mapped[str | None]
    error_message: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default="now()")
    finished_at: Mapped[datetime | None]
    expires_at: Mapped[datetime] = mapped_column(server_default="now() + interval '24 hours'")


class StatisticalAnalysis(Base):
    __tablename__ = "statistical_analyses"
    analysis_id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None]
    analysis_type: Mapped[str]
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB)
    dataset_version_id: Mapped[int | None]
    sample_size: Mapped[int | None]
    results: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    assumptions_checked: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    limitations: Mapped[str | None]
    duration_ms: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(server_default="now()")


class ExperimentConfiguration(Base):
    __tablename__ = "experiment_configurations"
    experiment_id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(unique=True)
    hypothesis: Mapped[str]
    primary_metric: Mapped[str]
    secondary_metrics: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    variants: Mapped[dict[str, float]] = mapped_column(JSONB)
    min_detectable_effect: Mapped[float]
    alpha: Mapped[float] = mapped_column(default=0.05)
    power: Mapped[float] = mapped_column(default=0.8)
    required_sample_per_variant: Mapped[int]
    status: Mapped[str] = mapped_column(default="draft")
    started_at: Mapped[datetime | None]
    stopped_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default="now()")


class ApiLimitPolicy(Base):
    __tablename__ = "api_limit_policies"
    policy_id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)
    requests_per_minute: Mapped[int]
    max_export_rows: Mapped[int | None]
    updated_at: Mapped[datetime] = mapped_column(server_default="now()")
