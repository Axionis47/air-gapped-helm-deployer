{{- define "airgap.image" -}}
{{- $image := required "all images must use private digest references" . -}}
{{- if not (regexMatch "^[a-z0-9.-]+(:[0-9]{1,5})?/fde-airgap/[a-z]+@sha256:[a-f0-9]{64}$" $image) -}}
{{- fail (printf "expected a private digest reference, got %q" $image) -}}
{{- end -}}
{{- $image | quote -}}
{{- end -}}
