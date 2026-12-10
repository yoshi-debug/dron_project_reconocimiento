#!/usr/bin/env bash
# Crea un certificado HTTPS autofirmado para usar el servidor de informes en la red local.
# Cifra el tráfico (fotos, coordenadas, cookie de sesión) entre la laptop y quien lo consulte.
# El navegador mostrará un aviso la primera vez porque no lo firma una autoridad pública:
# compara la huella SHA-256 que imprime este script y acepta la excepción.
#
# Uso (desde inspeccion-dron/):  tools/generar_certificado.sh
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
mkdir -p certs
SAN="DNS:localhost,IP:127.0.0.1"
for ip in $(hostname -I 2>/dev/null); do
  case "$ip" in *:*) ;; *) SAN="$SAN,IP:$ip" ;; esac      # solo IPv4
done
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 365 \
  -keyout certs/servidor.key -out certs/servidor.crt -subj "/CN=dron-informes" \
  -addext "subjectAltName=$SAN" 2>/dev/null
chmod 600 certs/servidor.key
echo "Certificado creado en certs/ (válido 365 días) para: $SAN"
echo -n "Huella SHA-256: "; openssl x509 -in certs/servidor.crt -noout -fingerprint -sha256 | cut -d= -f2
echo "Si cambia la IP de la laptop, vuelve a ejecutar este script."
