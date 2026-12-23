"""Production SQLAlchemy 2.0 + GeoAlchemy2 ORM schema for PostgreSQL + PostGIS."""
from datetime import datetime

from geoalchemy2 import Geometry
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import declarative_base

Base = declarative_base()


class Organization(Base):
    __tablename__ = "organizations"
    id = Column(Integer, primary_key=True)
    name = Column(String(160), nullable=False, unique=True)
    slug = Column(String(80), nullable=False, unique=True, index=True)
    storage_quota_mb = Column(Integer, default=51200)
    created_at = Column(DateTime, default=datetime.utcnow)


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String(80), nullable=False)
    email = Column(String(254), nullable=False, unique=True, index=True)
    password = Column(String(255), nullable=False)
    role = Column(String(32), nullable=False, default="survey_engineer")
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="SET NULL"), index=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class Project(Base):
    __tablename__ = "projects"
    id = Column(Integer, primary_key=True)
    project_name = Column(String(160), nullable=False)
    location = Column(String(200))
    description = Column(Text)
    client_name = Column(String(160))
    survey_date = Column(String(30))
    drone_model = Column(String(120))
    camera_info = Column(String(160))
    crs = Column(String(40), default="EPSG:4326")
    boundary_geom = Column(Geometry("POLYGON", srid=4326), nullable=True)
    archived = Column(Boolean, default=False)
    shared_with_org = Column(Boolean, default=False)
    status = Column(String(32), default="Pending", index=True)
    progress = Column(Integer, default=0)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="SET NULL"), index=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ProjectImage(Base):
    __tablename__ = "project_images"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    image_name = Column(String(255), nullable=False)
    original_name = Column(String(255))
    file_hash = Column(String(64), index=True)
    file_size = Column(Integer)
    width = Column(Integer)
    height = Column(Integer)
    lat = Column(Float)
    lon = Column(Float)
    alt = Column(Float)
    geom = Column(Geometry("POINT", srid=4326), nullable=True)
    camera_make = Column(String(100))
    camera_model = Column(String(100))
    quality_score = Column(Float)
    exposure_status = Column(String(32))
    is_duplicate = Column(Boolean, default=False)
    uploaded_at = Column(DateTime, default=datetime.utcnow)


class ProcessingNode(Base):
    __tablename__ = "processing_nodes"
    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    node_type = Column(String(24), nullable=False)
    url = Column(String(255))
    token = Column(String(255))
    status = Column(String(24), default="unknown")
    max_concurrency = Column(Integer, default=1)
    is_default = Column(Boolean, default=False)
    last_checked_at = Column(DateTime)


class ProcessingTask(Base):
    __tablename__ = "processing_tasks"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    task_name = Column(String(120), nullable=False)
    preset = Column(String(40), default="standard")
    backend = Column(String(24), default="docker_odm")
    node_id = Column(Integer, ForeignKey("processing_nodes.id", ondelete="SET NULL"))
    engine_task_id = Column(String(120))
    options_json = Column(Text, default="{}")
    status = Column(String(32), default="Queued", index=True)
    stage = Column(String(120))
    progress_pct = Column(Float)
    error_message = Column(Text)
    image_count = Column(Integer, default=0)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    created_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime)


class ProjectAsset(Base):
    __tablename__ = "project_assets"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    task_id = Column(Integer, ForeignKey("processing_tasks.id", ondelete="SET NULL"))
    asset_type = Column(String(40), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    file_path = Column(Text, nullable=False)
    file_size = Column(Integer)
    crs = Column(String(64))
    gsd_cm = Column(Float)
    width = Column(Integer)
    height = Column(Integer)
    stats_json = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)


class Measurement(Base):
    __tablename__ = "measurements"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    plot_name = Column(String(120), nullable=False)
    measurement_type = Column(String(24), default="area")
    area_sqm = Column(Float)
    perimeter_m = Column(Float)
    distance_m = Column(Float)
    volume_cut_m3 = Column(Float)
    volume_fill_m3 = Column(Float)
    volume_net_m3 = Column(Float)
    elevation_diff_m = Column(Float)
    geom = Column(Geometry("GEOMETRY", srid=4326), nullable=True)
    notes = Column(Text)
    server_verified = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class GroundControlPoint(Base):
    __tablename__ = "ground_control_points"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    label = Column(String(80), nullable=False)
    point_type = Column(String(20), default="gcp")
    crs = Column(String(40), default="EPSG:4326")
    x = Column(Float, nullable=False)
    y = Column(Float, nullable=False)
    z = Column(Float, nullable=False)
    geom = Column(Geometry("POINTZ", srid=4326), nullable=True)
    residual_x = Column(Float)
    residual_y = Column(Float)
    residual_z = Column(Float)
    rtk_ppk_flag = Column(String(16), default="none")


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    action = Column(String(80), nullable=False, index=True)
    resource_type = Column(String(60))
    resource_id = Column(String(60))
    details_json = Column(Text)
    ip_address = Column(String(64))
    created_at = Column(DateTime, default=datetime.utcnow, index=True)


Index("idx_project_images_proj_hash", ProjectImage.project_id, ProjectImage.file_hash)
