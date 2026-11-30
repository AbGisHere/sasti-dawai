# Used by `sam build` (BuildMethod: makefile). One shared code layout:
# each function gets its own handler (functions/<name>/app.py -> app.handler)
# plus the shared pipeline/ package and arm64 wheels of runtime deps.
# Excludes .venv, data/, tests/, scripts/ so packages stay small.
# Note: add `cp -r data/runtime ...` here if pipeline needs bundled files at runtime.

define build_fn
	cp functions/$(1)/app.py "$(ARTIFACTS_DIR)/app.py"
	cp -r pipeline "$(ARTIFACTS_DIR)/pipeline"
	find "$(ARTIFACTS_DIR)/pipeline" -name __pycache__ -prune -exec rm -rf {} +
	python3 -m pip install -r requirements.txt -t "$(ARTIFACTS_DIR)" \
		--platform manylinux2014_aarch64 --platform manylinux_2_28_aarch64 --implementation cp --python-version 3.12 \
		--only-binary=:all: --upgrade --no-compile
endef

build-UploadFunction:
	$(call build_fn,upload)
build-ProcessFunction:
	$(call build_fn,process)
build-WebhookFunction:
	$(call build_fn,webhook)
build-WhatsAppWorkerFunction:
	$(call build_fn,worker)
build-SuggestFunction:
	$(call build_fn,suggest)
build-MatchFunction:
	$(call build_fn,match)
