{{- define "play-magic.labels" -}}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/instance: {{ .Release.Name }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" }}
{{- end -}}

{{- define "play-magic.image" -}}
{{ .Values.image.repository }}:{{ .Values.image.tag | default .Chart.AppVersion }}
{{- end -}}

{{/* restricted Pod Security Standard, shared by the API and the migration */}}
{{- define "play-magic.podSecurityContext" -}}
runAsNonRoot: true
runAsUser: 1000
runAsGroup: 1000
fsGroup: 1000
seccompProfile:
  type: RuntimeDefault
{{- end -}}

{{- define "play-magic.containerSecurityContext" -}}
allowPrivilegeEscalation: false
capabilities:
  drop: ["ALL"]
{{- end -}}

{{/* pod of the decks Jobs; .root is the chart context, .args the script's arguments */}}
{{- define "play-magic.decksPod" -}}
metadata:
  labels:
    app.kubernetes.io/name: mtg-decks-refresh
spec:
  restartPolicy: Never
  serviceAccountName: mtg-decks-refresh
  {{- with .root.Values.imagePullSecrets }}
  imagePullSecrets:
    {{- toYaml . | nindent 4 }}
  {{- end }}
  securityContext:
    {{- include "play-magic.podSecurityContext" .root | nindent 4 }}
  containers:
    - name: decks
      image: {{ include "play-magic.image" .root }}
      imagePullPolicy: {{ .root.Values.image.pullPolicy }}
      command: ["python", "scripts/decks_publish.py"]
      {{- with .args }}
      args: {{ toJson . }}
      {{- end }}
      securityContext:
        {{- include "play-magic.containerSecurityContext" .root | nindent 8 }}
      env:
        - name: DECKS_CONFIGMAP
          value: mtg-decks-live
        - name: DECKS_NAMESPACE
          value: {{ .root.Release.Namespace }}
        - name: SPELLSLINGER_MCP_URL
          value: {{ .root.Values.decksRefresh.spellslingerUrl }}
        - name: MCM_CACHE_DIR
          value: /tmp/scryfall-cache
      resources:
        requests:
          cpu: 100m
          memory: 256Mi
        limits:
          memory: 1Gi
{{- end -}}
