/*
Validate with `terraform validate` and `terraform plan` locally on OrbStack;
for a real deploy either use the GCP free tier e2-micro or Vera-GCP emulator.
`terraform destroy` immediately after the demo.
*/

terraform {
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

resource "google_compute_router" "egress" {
  name    = "paper-aggregator-router"
  network = "default"
  region  = var.region
}

resource "google_compute_router_nat" "egress" {
  name                               = "paper-aggregator-nat"
  router                             = google_compute_router.egress.name
  region                             = var.region
  nat_ip_allocate_option             = "AUTO_ONLY"
  source_subnetwork_ip_ranges_to_nat = "ALL_SUBNETWORKS_ALL_IP_RANGES"
}

resource "google_compute_firewall" "frontend_http" {
  name    = "paper-aggregator-frontend-http"
  network = "default"

  allow {
    protocol = "tcp"
    ports    = ["80"]
  }

  source_ranges = ["0.0.0.0/0"]
  target_tags   = ["paper-frontend"]
}

resource "google_compute_firewall" "backend_from_frontend" {
  name    = "paper-aggregator-backend"
  network = "default"

  allow {
    protocol = "tcp"
    ports    = ["5000"]
  }

  source_tags = ["paper-frontend"]
  target_tags = ["paper-backend"]
}

resource "google_compute_firewall" "db_from_backend" {
  name    = "paper-aggregator-db"
  network = "default"

  allow {
    protocol = "tcp"
    ports    = ["5432"]
  }

  source_tags = ["paper-backend"]
  target_tags = ["paper-db"]
}

resource "google_compute_instance" "db" {
  name         = "paper-db"
  machine_type = var.machine_type
  zone         = var.zone
  tags         = ["paper-db"]

  boot_disk {
    initialize_params {
      image = "debian-cloud/debian-12"
      size  = 20
    }
  }

  network_interface {
    network = "default"
  }

  metadata_startup_script = templatefile("${path.module}/startup/db.sh.tftpl", {
    db_password = var.db_password
  })

  depends_on = [google_compute_router_nat.egress]
}

resource "google_compute_instance" "backend" {
  name         = "paper-backend"
  machine_type = var.machine_type
  zone         = var.zone
  tags         = ["paper-backend"]

  boot_disk {
    initialize_params {
      image = "debian-cloud/debian-12"
      size  = 20
    }
  }

  network_interface {
    network = "default"
  }

  metadata_startup_script = templatefile("${path.module}/startup/backend.sh.tftpl", {
    repo_url       = var.repo_url
    db_password    = var.db_password
    db_ip          = google_compute_instance.db.network_interface[0].network_ip
    secret_key     = var.secret_key
    paper_provider = var.paper_provider
  })

  depends_on = [
    google_compute_firewall.backend_from_frontend,
    google_compute_firewall.db_from_backend,
    google_compute_router_nat.egress,
  ]
}

resource "google_compute_instance" "frontend" {
  name         = "paper-frontend"
  machine_type = var.machine_type
  zone         = var.zone
  tags         = ["paper-frontend"]

  boot_disk {
    initialize_params {
      image = "debian-cloud/debian-12"
      size  = 20
    }
  }

  network_interface {
    network = "default"
    access_config {}
  }

  metadata_startup_script = templatefile("${path.module}/startup/frontend.sh.tftpl", {
    repo_url   = var.repo_url
    backend_ip = google_compute_instance.backend.network_interface[0].network_ip
  })

  depends_on = [
    google_compute_firewall.frontend_http,
    google_compute_firewall.backend_from_frontend,
    google_compute_router_nat.egress,
  ]
}
