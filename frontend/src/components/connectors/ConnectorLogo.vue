<template>
	<!-- On a white tile in both themes: several logos are dark ink, invisible on a dark surface. -->
	<span
		class="inline-flex shrink-0 items-center justify-center overflow-hidden rounded-lg bg-white ring-1 ring-black/10"
		:style="{ width: `${size}px`, height: `${size}px` }"
		data-testid="connector-logo"
	>
		<img
			:src="current"
			alt=""
			:width="inner"
			:height="inner"
			class="object-contain"
			draggable="false"
			@error="failed = true"
		/>
	</span>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue"

// The name sits beside the logo, so the image is decorative: `alt=""` keeps screen readers from reading it twice.
const { src, size = 40 } = defineProps<{ src: string; size?: number }>()

const FALLBACK = "/images/img-not-found.svg"

const failed = ref(false)
watch(
	() => src,
	() => {
		failed.value = false
	}
)

const current = computed(() => (failed.value ? FALLBACK : src))
const inner = computed(() => Math.round(size * 0.75))
</script>
