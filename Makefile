IMAGE ?= akeeller/apt-builder:trixie

.PHONY: help image shell download

help:
	@printf '%s\n' \
	    'make help      Show available commands' \
	    'make download  Fetch and verify the pinned Debian packages' \
	    'make image     Build the Debian repository tools image' \
	    'make shell     Open a disposable Bash shell in the image'

image:
	docker build --tag "$(IMAGE)" .

# Keep the checkout and host keyring out of the interactive container.
shell: image
	docker run --rm -it "$(IMAGE)"

download: image
	mkdir -p build/downloads
	docker run --rm --user "$$(id -u):$$(id -g)" \
	    -v "$(CURDIR)/scripts:/workspace/scripts:ro" \
	    -v "$(CURDIR)/config:/workspace/config:ro" \
	    -v "$(CURDIR)/packages:/workspace/packages:ro" \
	    -v "$(CURDIR)/build/downloads:/workspace/build/downloads" \
	    "$(IMAGE)" bash scripts/download.sh
