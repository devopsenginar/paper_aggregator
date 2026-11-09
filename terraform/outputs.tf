output "frontend_url" {
  description = "Public HTTP URL for the application frontend."
  value       = "http://${google_compute_instance.frontend.network_interface[0].access_config[0].nat_ip}"
}

output "frontend_external_ip" {
  description = "Public IP address of the Nginx frontend VM."
  value       = google_compute_instance.frontend.network_interface[0].access_config[0].nat_ip
}

output "backend_internal_ip" {
  description = "Private IP address of the Flask backend VM."
  value       = google_compute_instance.backend.network_interface[0].network_ip
}

output "db_internal_ip" {
  description = "Private IP address of the PostgreSQL VM."
  value       = google_compute_instance.db.network_interface[0].network_ip
}
