include $(TOPDIR)/rules.mk

PKG_NAME:=routerfw-acceptance-marker
PKG_VERSION:=1
PKG_RELEASE:=1

include $(INCLUDE_DIR)/package.mk

Build/Compile := :

define Package/routerfw-acceptance-marker
  SECTION:=utils
  CATEGORY:=Utilities
  TITLE:=routerFW acceptance marker package
endef

define Package/routerfw-acceptance-marker/install
	$(INSTALL_DIR) $(1)/usr/share/routerfw-acceptance
	$(INSTALL_DATA) ./files/marker.txt $(1)/usr/share/routerfw-acceptance/marker.txt
endef

$(eval $(call BuildPackage,routerfw-acceptance-marker))
