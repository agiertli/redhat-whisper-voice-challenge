{{- define "whisper-ui.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "whisper-ui.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{- define "whisper-ui.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "whisper-ui.labels" -}}
helm.sh/chart: {{ include "whisper-ui.chart" . }}
{{ include "whisper-ui.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{- define "whisper-ui.selectorLabels" -}}
app: whisper-ui
app.kubernetes.io/name: {{ include "whisper-ui.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{- define "whisper-ui.namespace" -}}
{{- default .Release.Namespace .Values.namespace }}
{{- end }}

{{/* Resolve once per render so the Secret and pod checksum use the same keys.
     lookup requires a server-side Helm upgrade; offline rendering generates keys. */}}
{{- define "whisper-ui.credentials" -}}
{{- if not (hasKey .Values "_resolvedCredentials") -}}
{{- $existing := (lookup "v1" "Secret" (include "whisper-ui.namespace" .) "whisper-tournament-secret") | default dict -}}
{{- $data := $existing.data | default dict -}}
{{- $secret := .Values.tournament.secret | default (get $data "TOURNAMENT_SECRET" | b64dec) | default (randAlphaNum 48) -}}
{{- $admin := .Values.tournament.adminToken | default (get $data "ADMIN_TOKEN" | b64dec) | default (randAlphaNum 32) -}}
{{- $_ := set .Values "_resolvedCredentials" (dict "TOURNAMENT_SECRET" $secret "ADMIN_TOKEN" $admin) -}}
{{- end -}}
{{- toYaml .Values._resolvedCredentials -}}
{{- end -}}

{{- define "whisper-ui.validate" -}}
{{- if not (semverCompare ">=2.12.0-0" (trimPrefix "v" .Values.image.tag)) -}}{{ fail "This chart requires UI v2.12.0 or newer (including release candidates); remove old image overrides before upgrading" }}{{- end -}}
{{- $phrases := .Files.Get "challenges.json" | mustFromJson -}}
{{- $pools := .Values.difficultyPools | mustFromJson -}}
{{- $languages := .Values.languageInfo | mustFromJson -}}
{{- $required := .Values.game.requiredLanguage -}}
{{- if not (get $phrases $required) -}}{{ fail "Choose game.requiredLanguage explicitly (installer: --language cs/sk/en); language must have challenge phrases" }}{{- end -}}
{{- if not (get $languages $required) -}}{{ fail "Required language missing from languageInfo" }}{{- end -}}
{{- if not (has .Values.asr.backend (list "whisper" "cohere" "dual")) -}}{{ fail "asr.backend must be whisper, cohere or dual" }}{{- end -}}
{{- if and (ne .Values.asr.backend "dual") (lt (float64 .Values.gpu.memoryUtilization) 0.5) -}}{{ fail "gpu.memoryUtilization below 0.5 is only allowed with asr.backend=dual (shared GPU)" }}{{- end -}}
{{- if eq .Values.asr.backend "dual" -}}
{{- if not .Values.cohere.languages -}}{{ fail "asr.backend=dual requires cohere.languages" }}{{- end -}}
{{- range $language := .Values.cohere.languages -}}
{{- if not (has $language $.Values.cohere.supportedLanguages) -}}{{ fail (printf "cohere.languages %s is not supported by Cohere" $language) }}{{- end -}}
{{- end -}}
{{- end -}}
{{- $supported := ternary .Values.cohere.supportedLanguages list (eq .Values.asr.backend "cohere") -}}
{{- if and $supported (not (has $required $supported)) -}}{{ fail (printf "game.requiredLanguage %s is not supported by asr.backend=cohere" $required) }}{{- end -}}
{{- range $difficulty := list "easy" "medium" "hard" -}}
{{- $pool := get $pools $difficulty -}}
{{- if not $pool -}}{{ fail (printf "Empty difficulty pool: %s" $difficulty) }}{{- end -}}
{{- range $language := $pool -}}
{{- if not (get $phrases $language) -}}{{ fail (printf "No phrases for pool language: %s" $language) }}{{- end -}}
{{- if not (get $languages $language) -}}{{ fail (printf "No languageInfo for: %s" $language) }}{{- end -}}
{{- if and $supported (not (has $language $supported)) -}}{{ fail (printf "Pool language %s is not supported by asr.backend=cohere" $language) }}{{- end -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/* ASR backend endpoint. whisper = chart-managed KServe vLLM; cohere = experimental upstream vLLM Deployment. */}}
{{- define "whisper-ui.asrModelName" -}}
{{- if eq .Values.asr.backend "cohere" -}}{{ .Values.cohere.servedModelName }}{{- else -}}{{ .Values.whisperApi.modelName }}{{- end -}}
{{- end -}}

{{- define "whisper-ui.asrBaseUrl" -}}
{{- if eq .Values.asr.backend "cohere" -}}
http://{{ .Values.cohere.servedModelName }}.{{ include "whisper-ui.namespace" . }}.svc.cluster.local:8080/v1
{{- else -}}
http://{{ .Values.whisperApi.modelName }}-metrics.{{ include "whisper-ui.namespace" . }}.svc.cluster.local:8080/v1
{{- end -}}
{{- end -}}

{{- define "whisper-ui.asrDisplayName" -}}
{{- if eq .Values.asr.backend "cohere" -}}{{ .Values.cohere.displayName }}{{- else if eq .Values.asr.backend "dual" -}}{{ .Values.whisperApi.displayName }} + {{ .Values.cohere.displayName }}{{- else -}}{{ .Values.whisperApi.displayName }}{{- end -}}
{{- end -}}

{{/* dual: languages routed to Cohere; every other language stays on Whisper. */}}
{{- define "whisper-ui.asrRoutes" -}}
{{- if eq .Values.asr.backend "dual" -}}
{{- list (dict "url" (printf "http://%s.%s.svc.cluster.local:8080/v1/audio/transcriptions" .Values.cohere.servedModelName (include "whisper-ui.namespace" .)) "model" .Values.cohere.servedModelName "languages" .Values.cohere.languages) | toJson -}}
{{- end -}}
{{- end -}}
