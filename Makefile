IMAGE ?= akeeller/apt-builder:trixie

.PHONY: help image shell

help:
	@printf '%s\n' \
	    'make help   Show available commands' \
	    'make image  Build the Debian repository tools image' \
	    'make shell  Open a disposable Bash shell in the image'

image:
	docker build --tag "$(IMAGE)" .

# Keep the checkout and host keyring out of the interactive container.
shell: image
	docker run --rm -it "$(IMAGE)"
